"""A captain's reported score is final at once; the other captain is told, can
flag it to staff, and the flag reaches the staff page and the staff log. No
flag ever changes a score."""
from dataclasses import replace

import pytest

from app import config, db, notify, result_flags
from conftest import refuse_database, sign_in

STAFF = 218890328273321984
CAP_A, CAP_B, PLAYER_B, OUTSIDER = 486227681885683721, 486227681885683722, 486227681885683723, 486227681885683724
TEAM_A, TEAM_B, TEAM_C = 10, 20, 30


def ident(did, team, captain=1, name=None):
    return {"player_id": did % 1000, "discord_id": did, "discord_name": "n", "is_captain": captain,
            "display_name": name or f"p{did % 1000}", "steam_id": "STEAM_0:0:1", "team_id": team,
            "team_name": {TEAM_A: "Alpha", TEAM_B: "Bravo", TEAM_C: "Charlie"}[team],
            "team_tag": "T", "seed": 1, "registered_by": None, "approved_at": None}


PEOPLE = {CAP_A: ident(CAP_A, TEAM_A), CAP_B: ident(CAP_B, TEAM_B, name="Bcap"),
          PLAYER_B: ident(PLAYER_B, TEAM_B, captain=0), OUTSIDER: ident(OUTSIDER, TEAM_C)}


@pytest.fixture
def board(fake_db, monkeypatch):
    """One reported group match, Alpha 100-90 Bravo, reported by Alpha's captain."""
    fake_db.admins = []
    fake_db.match = {"team_a_id": TEAM_A, "team_b_id": TEAM_B, "score_a": 100, "score_b": 90,
                     "winner_team_id": TEAM_A, "status": "final", "a_name": "Alpha", "b_name": "Bravo"}
    fake_db.reporter = CAP_A
    fake_db.flags = []
    fake_db.dms = []
    fake_db.alerts = []
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", lambda p: PEOPLE.get(p[0]))
    fake_db.add("FROM lan_schedule m JOIN lan_teams ta ON ta.id=m.team_a_id JOIN lan_teams tb ON tb.id=m.team_b_id WHERE m.id=%s",
                lambda p: dict(fake_db.match) if str(p[0]) == "7" else None)
    fake_db.add("FROM lan_bracket b LEFT JOIN lan_teams ta ON ta.id=b.team_a_id LEFT JOIN lan_teams tb ON tb.id=b.team_b_id WHERE b.mkey=%s",
                lambda p: dict(fake_db.match) if p[0] == "QF1" else None)
    fake_db.add("FROM lan_schedule WHERE id=%s", lambda p: dict(fake_db.match))
    fake_db.add("FROM lan_bracket WHERE mkey=%s", lambda p: dict(fake_db.match))
    fake_db.add("FROM lan_bracket WHERE edition=%s LIMIT 1", None)
    fake_db.add("SELECT v FROM lan_settings", None)
    fake_db.add("SELECT actor FROM lan_result_audit WHERE edition=%s AND scope=%s AND ref=%s",
                lambda p: {"actor": fake_db.reporter})
    fake_db.add("FROM lan_result_audit a JOIN",
                lambda p: [{"ref": "7" if p[1] == "schedule" else "QF1", "actor": fake_db.reporter,
                            "new_a": 100, "new_b": 90, "created_at": None}])
    fake_db.add("FROM lan_result_flags WHERE edition=%s AND resolved_at IS NULL", lambda p: fake_db.flags)
    monkeypatch.setattr(notify, "notify_captains",
                        lambda teams, content: fake_db.dms.append((list(teams), content)) or 1)
    monkeypatch.setattr(notify, "staff_alert", lambda content: fake_db.alerts.append(content) or True)
    return fake_db


def flag(client, scope="schedule", ref="7", note="it was 90-100"):
    return client.post("/result/flag", data={"scope": scope, "ref": ref, "note": note},
                       follow_redirects=False)


def rows(board, prefix):
    return [p for sql, p in board.writes if sql.startswith(prefix)]


OPEN_FLAG = {"id": 5, "scope": "schedule", "ref": "7", "team_id": TEAM_B, "flagged_by": CAP_B,
             "flagged_name": "Bcap", "score_a": 100, "score_b": 90, "note": "it was 90-100",
             "created_at": "2027-06-12 15:00:00"}


# ── the report stays final, and the other captain is told ────────────────
def test_a_captains_report_is_final_at_once_and_dms_the_other_captain(client, board):
    board.match.update(score_a=None, score_b=None, status="pending", winner_team_id=None)
    sign_in(client, CAP_A)
    r = client.post("/schedule/report", data={"match_id": "7", "score_a": "100", "score_b": "90"},
                    follow_redirects=False)
    assert r.status_code == 303
    [update] = rows(board, "UPDATE lan_schedule")
    assert update[:3] == (100, 90, TEAM_A)                # stored as final, no pending state
    [(teams, content)] = board.dms
    assert teams == [TEAM_B] and "100-90" in content and "flag it to staff" in content
    assert rows(board, "INSERT INTO lan_result_flags") == []


def test_a_series_report_dms_the_other_captain_too(client, board, monkeypatch):
    from app import bracket
    board.match.update(score_a=None, score_b=None, status="pending", winner_team_id=None)
    board.reporter = CAP_B
    monkeypatch.setattr(bracket, "resolve_dependents", lambda: None)
    monkeypatch.setattr(bracket, "series_locked", lambda k: False)
    monkeypatch.setattr(bracket, "unlocked", lambda k: ("", ()))
    sign_in(client, CAP_B)
    r = client.post("/bracket/report", data={"mkey": "QF1", "score_a": "0", "score_b": "1"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert [t for t, _ in board.dms] == [[TEAM_A]]


def test_a_staff_report_dms_nobody(client, board):
    board.admins = [{"discord_id": STAFF, "label": "staff"}]
    sign_in(client, STAFF)
    client.post("/schedule/report", data={"match_id": "7", "score_a": "100", "score_b": "90"},
                follow_redirects=False)
    assert board.dms == []


def test_the_dm_is_a_no_op_without_a_bot_token(board, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(db, "_connect", refuse_database)
    monkeypatch.setattr(notify, "settings", replace(config.settings, discord_bot_token=""))
    assert result_flags.tell_other_captain("schedule", "7", TEAM_B, 100, 90, "http://x/schedule") == 0


def test_a_failed_name_lookup_never_breaks_the_report(board):
    board.rules.insert(0, ("FROM lan_schedule m JOIN lan_teams ta", lambda p: 1 / 0))
    assert result_flags.tell_other_captain("schedule", "7", TEAM_B, 100, 90, "http://x") == 1
    assert "your match 100-90" in board.dms[0][1]


# ── the notice on the site ───────────────────────────────────────────────
MATCH_ROW = {"ref": 7, "team_a_id": TEAM_A, "team_b_id": TEAM_B, "a_name": "Alpha", "b_name": "Bravo",
             "score_a": 100, "score_b": 90, "label": "Round 1"}


def test_the_other_captain_is_shown_the_reported_score(board):
    [n] = result_flags.notices("schedule", [MATCH_ROW], PEOPLE[CAP_B])
    assert (n["ref"], n["scope"], n["flagged"]) == (7, "schedule", False)


def test_the_captain_who_reported_it_gets_no_notice(board):
    assert result_flags.notices("schedule", [MATCH_ROW], PEOPLE[CAP_A]) == []


@pytest.mark.parametrize("who", [PLAYER_B, OUTSIDER, None])
def test_only_a_captain_of_one_of_the_two_teams_gets_a_notice(board, who):
    assert result_flags.notices("schedule", [MATCH_ROW], PEOPLE.get(who)) == []


def test_an_unreported_match_gives_no_notice(board):
    assert result_flags.notices("schedule", [dict(MATCH_ROW, score_a=None, score_b=None)],
                                PEOPLE[CAP_B]) == []


def test_a_flagged_result_shows_as_flagged_not_as_a_second_button(board):
    board.flags = [OPEN_FLAG]
    [n] = result_flags.notices("schedule", [MATCH_ROW], PEOPLE[CAP_B])
    assert n["flagged"] is True


def test_the_notice_renders_with_the_flag_form(board):
    from app.templating import templates
    html = templates.env.get_template("_result_notices.html").render(
        result_notices=result_flags.notices("schedule", [MATCH_ROW], PEOPLE[CAP_B]),
        url_for=lambda name: "/" + name)
    assert "100–90" in html and "Flag to staff" in html and 'name="ref" value="7"' in html
    board.flags = [OPEN_FLAG]
    html = templates.env.get_template("_result_notices.html").render(
        result_notices=result_flags.notices("schedule", [MATCH_ROW], PEOPLE[CAP_B]),
        url_for=lambda name: "/" + name)
    assert "You flagged this to staff" in html and "Flag to staff</button>" not in html


@pytest.mark.parametrize("tpl", ["schedule.html", "bracket.html"])
def test_both_result_pages_include_the_notice(tpl):
    from pathlib import Path
    src = (Path(result_flags.__file__).parent / "templates" / tpl).read_text(encoding="utf-8")
    assert '{% include "_result_notices.html" %}' in src


# ── flagging ─────────────────────────────────────────────────────────────
def test_the_other_captain_flags_it_and_the_score_does_not_move(client, board):
    sign_in(client, CAP_B)
    r = flag(client)
    assert r.status_code == 303 and r.headers["location"].endswith("/schedule")
    [txn] = board.txns
    assert txn[0].startswith("INSERT INTO lan_result_flags") and txn[1].startswith("INSERT INTO lan_admin_audit")
    [f] = rows(board, "INSERT INTO lan_result_flags")
    assert f == (config.edition(), "schedule", "7", TEAM_B, CAP_B, "Bcap", 100, 90, "it was 90-100")
    [a] = rows(board, "INSERT INTO lan_admin_audit")
    assert (a[0], a[1], a[2], a[3], a[4], a[5]) == (CAP_B, "Bcap", "result_flag", "schedule:7", "100-90", "it was 90-100")
    assert rows(board, "UPDATE lan_schedule") == [] and rows(board, "UPDATE lan_bracket") == []
    assert len(board.alerts) == 1 and "Bcap" in board.alerts[0] and "100-90" in board.alerts[0]


def test_a_series_can_be_flagged_and_returns_to_the_bracket(client, board):
    sign_in(client, CAP_B)
    r = flag(client, scope="bracket", ref="QF1", note="")
    assert r.status_code == 303 and r.headers["location"].endswith("/bracket")
    [f] = rows(board, "INSERT INTO lan_result_flags")
    assert f[1:3] == ("bracket", "QF1") and f[-1] is None
    assert rows(board, "INSERT INTO lan_admin_audit")[0][5] == "flagged as wrong"


def test_the_reporter_cannot_flag_their_own_report(client, board):
    sign_in(client, CAP_A)
    assert flag(client).status_code == 400 and board.writes == []


@pytest.mark.parametrize("who,code", [(None, 401), (PLAYER_B, 403), (OUTSIDER, 403)])
def test_only_a_captain_of_one_of_the_two_teams_can_flag(client, board, who, code):
    if who:
        sign_in(client, who)
    assert flag(client).status_code == code and board.writes == []


def test_a_match_with_no_result_cannot_be_flagged(client, board):
    board.match.update(score_a=None, score_b=None, status="pending")
    sign_in(client, CAP_B)
    assert flag(client).status_code == 400 and board.writes == []


@pytest.mark.parametrize("scope,ref,code", [("schedule", "999", 404), ("demo", "7", 400), ("schedule", "", 400)])
def test_a_flag_for_nothing_is_refused(client, board, scope, ref, code):
    sign_in(client, CAP_B)
    assert flag(client, scope=scope, ref=ref).status_code == code and board.writes == []


def test_a_second_flag_from_the_same_team_is_not_a_second_row(client, board):
    board.flags = [OPEN_FLAG]
    sign_in(client, CAP_B)
    assert flag(client).status_code == 303
    assert board.writes == [] and board.alerts == []


def test_a_long_note_is_cut_to_the_column(client, board):
    sign_in(client, CAP_B)
    flag(client, note="x" * 500)
    assert len(rows(board, "INSERT INTO lan_result_flags")[0][-1]) == 240


# ── staff ────────────────────────────────────────────────────────────────
def test_open_flags_show_on_the_staff_page(client, board, monkeypatch):
    from app.routes import admin_routes
    board.flags = [dict(OPEN_FLAG)]
    seen = admin_routes._open_result_flags()
    assert seen[0]["match"]["a_name"] == "Alpha" and seen[0]["note"] == "it was 90-100"
    from app.templating import templates
    src = templates.env.loader.get_source(templates.env, "admin.html")[0]
    assert "Score flagged as wrong" in src and "result_flag_resolve" in src


def test_a_missing_flags_table_does_not_break_the_staff_page(board):
    from app.routes import admin_routes
    board.rules.insert(0, ("FROM lan_result_flags", lambda p: 1 / 0))
    assert admin_routes._open_result_flags() == []


def test_staff_resolve_a_flag_in_one_logged_transaction(client, board):
    board.admins = [{"discord_id": STAFF, "label": "staff"}]
    sign_in(client, STAFF)
    r = client.post("/admin/result-flag/resolve", data={"flag_id": "5"}, follow_redirects=False)
    assert r.status_code == 303
    [txn] = board.txns
    assert txn[0].startswith("INSERT INTO lan_admin_audit") and " SELECT " in txn[0] and "FROM lan_result_flags WHERE id=%s AND resolved_at IS NULL" in txn[0]
    assert txn[1].startswith("UPDATE lan_result_flags SET resolved_at=CURRENT_TIMESTAMP, resolved_by=%s WHERE id=%s AND resolved_at IS NULL")
    audit = board.writes[0][1]
    assert (audit[0], audit[2], audit[3], audit[4], audit[5]) == (STAFF, "result_flag_resolve", "flag:5", "open", "resolved")
    assert board.writes[1][1] == (STAFF, 5)


@pytest.mark.parametrize("who", [None, CAP_B])
def test_only_staff_resolve(client, board, who):
    if who:
        sign_in(client, who)
    r = client.post("/admin/result-flag/resolve", data={"flag_id": "5"}, follow_redirects=False)
    assert r.status_code == 403 and board.writes == []
