"""A forfeit or a no-show is a result with a winner and no score: a win and a
loss for the record and the tiebreaks, no score differential for either side,
recorded by staff only, logged twice, and labelled on the schedule and bracket."""
from pathlib import Path

import pytest

from app import bracket, config, forfeits
from app import schedule as sched
from app.standings import compute_standings
from conftest import sign_in

STAFF = 218890328273321984
CAPTAIN = 486227681885683721
TEAM_A, TEAM_B = 10, 20
TEMPLATES = Path(forfeits.__file__).parent / "templates"

TEAMS = [{"id": i, "name": f"T{i}", "tag": f"T{i}", "seed": i} for i in range(1, 5)]


def played(a, b, sa, sb):
    return {"team_a_id": a, "team_b_id": b, "score_a": sa, "score_b": sb, "status": "final",
            "winner_team_id": a if sa > sb else b}


def forfeited(a, b, winner):
    return {"team_a_id": a, "team_b_id": b, "score_a": None, "score_b": None, "status": "final",
            "winner_team_id": winner}


# ── standings and tiebreaks ──────────────────────────────────────────────
def test_a_forfeit_is_a_win_and_a_loss_with_no_differential_for_either_side():
    by = {r["team"]["id"]: r for r in compute_standings(TEAMS, [forfeited(1, 2, 1)])}
    assert (by[1]["wins"], by[1]["losses"], by[1]["played"]) == (1, 0, 1)
    assert (by[2]["wins"], by[2]["losses"], by[2]["played"]) == (0, 1, 1)
    assert by[1]["diff"] == by[2]["diff"] == 0
    assert (by[1]["pf"], by[1]["pa"], by[2]["pf"], by[2]["pa"]) == (0, 0, 0, 0)
    assert by[1]["forfeit_wins"] == 1 and by[2]["forfeit_wins"] == 0


def test_the_winner_is_whoever_staff_named_whichever_side_they_sit_on():
    by = {r["team"]["id"]: r for r in compute_standings(TEAMS, [forfeited(1, 2, 2)])}
    assert by[2]["wins"] == 1 and by[1]["losses"] == 1


def test_a_forfeit_win_leaves_the_played_differential_exactly_as_it_was():
    with_ff = compute_standings(TEAMS, [played(1, 3, 120, 80), forfeited(1, 2, 1)])
    without = compute_standings(TEAMS, [played(1, 3, 120, 80)])
    diff = lambda rows: {r["team"]["id"]: r["diff"] for r in rows}  # noqa: E731
    assert diff(with_ff) == diff(without) == {1: 40, 2: 0, 3: -40, 4: 0}


def test_a_forfeit_win_counts_toward_the_opponents_buchholz():
    # 3 beat 1 on the board; 1 then takes a forfeit from 2, which lifts 3's Buchholz.
    rows = compute_standings(TEAMS, [played(3, 1, 100, 90), forfeited(1, 2, 1)])
    by = {r["team"]["id"]: r for r in rows}
    assert by[3]["buchholz"] == 1 and by[2]["buchholz"] == 1


def test_a_forfeit_counts_as_the_head_to_head_between_two_tied_teams():
    """2 and 3 are level on wins and Buchholz and 2 has the far better
    differential; only 3's forfeit win over 2 can put 3 above."""
    matches = [played(1, 2, 5, 0), played(1, 3, 5, 0), forfeited(3, 2, 3),
               played(2, 4, 50, 0), played(4, 3, 50, 0)]
    rows = compute_standings(TEAMS, matches)
    by = {r["team"]["id"]: r for r in rows}
    ids = [r["team"]["id"] for r in rows]
    assert by[2]["wins"] == by[3]["wins"] == 1 and by[2]["buchholz"] == by[3]["buchholz"]
    assert by[2]["diff"] > by[3]["diff"]
    assert ids.index(3) < ids.index(2)


def test_a_typed_forfeit_score_would_have_moved_the_table_and_a_forfeit_does_not():
    """The reason for the rule: 2 and 3 are level on record, head-to-head and
    Buchholz, so the differential decides between them."""
    base = [played(2, 4, 110, 100), played(3, 4, 105, 100)]
    order = lambda ms: [r["team"]["id"] for r in compute_standings(TEAMS, ms)]  # noqa: E731
    assert order(base + [forfeited(3, 1, 3), forfeited(2, 1, 2)]).index(2) < \
        order(base + [forfeited(3, 1, 3), forfeited(2, 1, 2)]).index(3)
    assert order(base + [played(3, 1, 500, 0), forfeited(2, 1, 2)]).index(3) < \
        order(base + [played(3, 1, 500, 0), forfeited(2, 1, 2)]).index(2)


def test_a_final_row_with_no_score_and_no_winner_counts_for_nothing():
    row = dict(forfeited(1, 2, None))
    by = {r["team"]["id"]: r for r in compute_standings(TEAMS, [row])}
    assert by[1]["played"] == by[2]["played"] == 0


def test_a_pending_match_with_a_stray_winner_is_not_a_forfeit():
    row = dict(forfeited(1, 2, 1), status="pending")
    assert compute_standings(TEAMS, [row])[0]["played"] == 0
    assert forfeits.is_forfeit(row) is False


# ── recording one ────────────────────────────────────────────────────────
@pytest.fixture
def desk(fake_db, monkeypatch):
    fake_db.admins = [{"discord_id": STAFF, "label": "staff"}]
    fake_db.match = {"team_a_id": TEAM_A, "team_b_id": TEAM_B, "score_a": None, "score_b": None,
                     "winner_team_id": None, "status": "pending"}
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                lambda p: {"player_id": 1, "discord_id": CAPTAIN, "discord_name": "cap",
                           "display_name": "cap", "steam_id": "STEAM_0:0:1", "is_captain": 1,
                           "team_id": TEAM_A, "team_name": "A", "team_tag": "A", "seed": 1,
                           "registered_by": None, "approved_at": None}
                if p[0] == CAPTAIN else None)
    fake_db.add("FROM lan_schedule WHERE id=%s", lambda p: dict(fake_db.match) if p[0] == 7 else None)
    fake_db.add("FROM lan_bracket WHERE mkey=%s", lambda p: dict(fake_db.match) if p[0] == "QF1" else None)
    fake_db.resolved = []
    monkeypatch.setattr(bracket, "resolve_dependents", lambda: fake_db.resolved.append(1))
    monkeypatch.setattr(bracket, "cascade_stmts", lambda *a, **k: [])
    return fake_db


def group(client, **data):
    return client.post("/admin/schedule/forfeit", follow_redirects=False,
                       data={"match_id": "7", "winner": "b", "kind": "noshow", **data})


def series(client, **data):
    return client.post("/admin/bracket/forfeit", follow_redirects=False,
                       data={"mkey": "QF1", "winner": "a", "kind": "forfeit", **data})


def rows(desk, prefix):
    return [p for sql, p in desk.writes if sql.startswith(prefix)]


def test_staff_record_a_group_no_show_in_one_transaction_with_both_logs(client, desk):
    sign_in(client, STAFF)
    assert group(client).status_code == 303
    [txn] = desk.txns
    assert txn[0].startswith("UPDATE lan_schedule SET score_a=NULL, score_b=NULL, winner_team_id=%s, status='final'")
    assert txn[1].startswith("INSERT INTO lan_result_audit") and txn[2].startswith("INSERT INTO lan_admin_audit")
    assert desk.writes[0][1] == (TEAM_B, STAFF, 7, config.edition())
    audit = desk.writes[1][1]
    assert audit[:4] == (config.edition(), "schedule", "7", "noshow")
    assert audit[8:12] == (None, None, TEAM_B, "final")       # new: no score, a winner, final
    staff_log = desk.writes[2][1]
    assert (staff_log[0], staff_log[2], staff_log[3], staff_log[4]) == (STAFF, "result_forfeit", "match:7", "pending")
    assert staff_log[5] == f"noshow: team {TEAM_B} wins"


def test_a_forfeit_over_a_reported_score_logs_the_score_it_replaced(client, desk):
    desk.match.update(score_a=120, score_b=80, winner_team_id=TEAM_A, status="final")
    sign_in(client, STAFF)
    group(client, kind="forfeit", winner="a")
    assert desk.writes[1][1][:8] == (config.edition(), "schedule", "7", "forfeit", 120, 80, TEAM_A,
                                     "final")
    assert desk.writes[2][1][4] == "120-80"


def test_staff_record_a_series_forfeit_and_the_winner_advances(client, desk):
    sign_in(client, STAFF)
    assert series(client).status_code == 303
    [txn] = desk.txns
    assert txn[0].startswith("UPDATE lan_bracket SET score_a=NULL, score_b=NULL, winner_team_id=%s, status='final' WHERE mkey=%s")
    assert desk.writes[0][1] == (TEAM_A, "QF1", config.edition())
    assert desk.writes[1][1][:4] == (config.edition(), "bracket", "QF1", "forfeit")
    assert desk.writes[2][1][2:4] == ("result_forfeit", "bracket:QF1")
    assert desk.resolved == [1]


def test_a_series_whose_teams_are_not_known_yet_cannot_be_forfeited(client, desk):
    desk.match["team_b_id"] = None
    sign_in(client, STAFF)
    assert series(client).status_code == 400 and desk.writes == [] and desk.resolved == []


@pytest.mark.parametrize("post", [group, series])
@pytest.mark.parametrize("bad", [{"kind": "walkover"}, {"kind": ""}, {"winner": ""}, {"winner": "c"}])
def test_an_unknown_kind_or_no_winner_records_nothing(client, desk, post, bad):
    sign_in(client, STAFF)
    assert post(client, **bad).status_code == 400 and desk.writes == []


@pytest.mark.parametrize("post", [group, series])
@pytest.mark.parametrize("who", [None, CAPTAIN])
def test_only_staff_can_record_a_forfeit(client, desk, post, who):
    if who:
        sign_in(client, who)
    assert post(client).status_code == 403 and desk.writes == []


def test_an_unknown_match_records_nothing(client, desk):
    sign_in(client, STAFF)
    assert group(client, match_id="999").status_code == 400
    assert series(client, mkey="ZZ9").status_code == 400
    assert desk.writes == []


def test_a_captain_still_cannot_report_a_scoreless_result(client, desk):
    desk.add("FROM lan_bracket WHERE edition=%s LIMIT 1", None)
    from test_any_field_pages import _field
    _field(desk, 10)  # the refusal re-renders the schedule page
    sign_in(client, CAPTAIN)
    r = client.post("/schedule/report", data={"match_id": "7", "score_a": "", "score_b": ""},
                    follow_redirects=False)
    assert r.status_code == 400 and desk.writes == []


# ── how it shows ─────────────────────────────────────────────────────────
def test_the_label_names_which_of_the_two_it_was(fake_db):
    fake_db.add("FROM lan_result_audit a JOIN",
                [{"ref": "7", "action": "noshow"}, {"ref": "8", "action": "forfeit"},
                 {"ref": "9", "action": "report"}])
    known = forfeits.kinds("schedule")
    assert known == {"7": "noshow", "8": "forfeit"}
    ff = forfeited(1, 2, 1)
    assert forfeits.label(ff, 7, known) == "No-show"
    assert forfeits.label(ff, 8, known) == "Forfeit"
    assert forfeits.label(played(1, 2, 5, 0), 7, known) == ""


def test_the_label_falls_back_to_forfeit_when_the_log_cannot_say(fake_db):
    def down(params):
        raise RuntimeError("db down")
    fake_db.add("FROM lan_result_audit a JOIN", down)
    assert forfeits.kinds("schedule") == {}
    assert forfeits.label(forfeited(1, 2, 1), 7, {}) == "Forfeit"


def test_a_teams_own_match_list_marks_the_forfeit(monkeypatch):
    row = dict(forfeited(TEAM_A, TEAM_B, TEAM_A), id=7, round=1, station=None, map=None,
               a_name="A", b_name="B", a_tag="A", b_tag="B", a_seed=1, b_seed=2)
    monkeypatch.setattr(sched, "get_matches", lambda *a: [row])
    monkeypatch.setattr(sched, "slot_plan", lambda *a, **k: {})
    monkeypatch.setattr(sched, "saturday_timetable", lambda *a, **k: [])
    monkeypatch.setattr(sched, "round_times", lambda *a, **k: {})
    monkeypatch.setattr(sched, "match_time", lambda *a, **k: None)
    [mine] = sched.team_schedule(TEAM_A)
    assert mine["forfeit"] is True and mine["result"] == "W"
    [theirs] = sched.team_schedule(TEAM_B)
    assert theirs["forfeit"] is True and theirs["result"] == "L"


@pytest.mark.parametrize("tpl,needle", [
    ("schedule.html", "{% if m.forfeit %}"), ("bracket.html", "{% if s.forfeit %}"),
    ("_team_schedule.html", '{% if m.forfeit %}<span class="tm-forfeit">forfeit'),
])
def test_each_result_page_shows_the_forfeit_in_place_of_a_score(tpl, needle):
    assert needle in (TEMPLATES / tpl).read_text(encoding="utf-8")


@pytest.mark.parametrize("tpl,route", [("schedule.html", "schedule_forfeit"),
                                       ("bracket.html", "bracket_forfeit")])
def test_the_desk_form_is_inside_a_staff_only_block(tpl, route):
    src = (TEMPLATES / tpl).read_text(encoding="utf-8")
    at = src.index("url_for('%s')" % route)
    opened = src.rfind("{% if is_admin", 0, at)
    assert opened != -1 and "{% endif %}" not in src[opened:at]
