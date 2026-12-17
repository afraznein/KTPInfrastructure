"""Registration through the real routes, against the schema migrate.py built.
Discord ids and SteamIDs are made up."""
import re
from pathlib import Path

import pymysql
import pytest

from app import db, registration
from mysql_helpers import (EDITION, OTHER_EDITION, STAFF, make_player, make_team, one,
                           prove_steam, rows, sign_in)

MIG = Path(__file__).resolve().parents[1] / "migrations"
CAPTAIN, JOINER, LATE = 100000000000000911, 100000000000000912, 100000000000000913
STEAM_A, STEAM_B, STEAM_C = "STEAM_0:1:11111", "STEAM_0:0:22222", "STEAM_0:1:33333"


def post(c, path, **data):
    return c.post(path, data=data, follow_redirects=False)


def register(c, name="Alpha", steam=STEAM_A):
    prove_steam(c, steam)
    return post(c, "/register", name=name, tag="ALP", display_name="cap", accept_rules="1")


def make_invite(c, label="rifle"):
    assert post(c, "/register/invite", label=label).status_code == 303
    return re.findall(r"/invite/([A-Za-z0-9_-]{20,})", c.get("/register").text)[-1]


def accept(c, token, steam=STEAM_B, alias="joiner"):
    prove_steam(c, steam)
    return post(c, f"/invite/{token}", display_name=alias, accept_rules="1")


# ── the schema itself ────────────────────────────────────────────────────
def test_every_migration_file_is_recorded():
    files = sorted(p.name for p in MIG.glob("*.sql"))
    recorded = [r["filename"] for r in rows("SELECT filename FROM lan_schema_migrations "
                                            "ORDER BY filename")]
    assert files and recorded == files


def test_health_reports_the_newest_migration(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["migration"] == max(p.name for p in MIG.glob("*.sql"))


def test_a_player_cannot_point_at_another_editions_team():
    past = make_team("Past", edition=OTHER_EDITION)
    with pytest.raises(pymysql.err.IntegrityError):
        make_player(past, "stray", STEAM_A, CAPTAIN, edition=EDITION)


def test_one_discord_account_per_edition():
    t = make_team("Alpha")
    make_player(t, "one", STEAM_A, CAPTAIN)
    with pytest.raises(pymysql.err.IntegrityError):
        make_player(t, "two", STEAM_B, CAPTAIN)


# ── the walk ─────────────────────────────────────────────────────────────
def test_a_captain_registers_and_is_the_first_player(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    team = one("SELECT id, edition, approved_at FROM lan_teams WHERE name=%s", "Alpha")
    assert team["edition"] == EDITION and team["approved_at"] is None
    cap = rows("SELECT discord_id, is_captain, steam_id FROM lan_players WHERE team_id=%s",
               team["id"])
    assert cap == [{"discord_id": CAPTAIN, "is_captain": 1, "steam_id": STEAM_A}]


def test_an_invite_seats_exactly_one_player(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)

    sign_in(client, JOINER, "joiner")
    assert accept(client, token).status_code == 303
    sign_in(client, LATE, "late")
    assert accept(client, token, steam=STEAM_C, alias="late").status_code == 410

    inv = one("SELECT id, accepted_by FROM lan_invites")
    assert inv["accepted_by"] == JOINER
    seated = rows("SELECT discord_id FROM lan_players WHERE invite_id=%s", inv["id"])
    assert seated == [{"discord_id": JOINER}]


def test_an_invite_takes_over_the_row_staff_added_for_that_steam_account(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    team = one("SELECT id FROM lan_teams WHERE name=%s", "Alpha")["id"]
    staff_row = make_player(team, "walkin", "STEAM_1:0:22222", None)
    token = make_invite(client)

    sign_in(client, JOINER, "joiner")
    assert accept(client, token).status_code == 303
    inv = one("SELECT id, accepted_by FROM lan_invites")
    assert inv["accepted_by"] == JOINER
    assert rows("SELECT id, discord_id, steam_id, invite_id FROM lan_players WHERE team_id=%s "
                "AND is_captain=0", team) == [
        {"id": staff_row, "discord_id": JOINER, "steam_id": STEAM_B, "invite_id": inv["id"]}]


def test_an_invite_revoked_after_it_was_read_seats_nobody(client, monkeypatch):
    """The page read the invite as live; it was revoked before the insert ran.
    The seat comes from the invite row, so INSERT ... SELECT finds nothing."""
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    stale = registration.invite_by_token(token)
    db.execute("UPDATE lan_invites SET revoked_at=NOW(), revoked_by=%s", (CAPTAIN,))
    monkeypatch.setattr(registration, "invite_by_token", lambda raw: stale)

    sign_in(client, JOINER, "joiner")
    assert accept(client, token).status_code == 410
    assert rows("SELECT id FROM lan_players WHERE discord_id=%s", JOINER) == []


def test_one_invite_row_cannot_seat_two_players():
    sign_team = make_team("Alpha")
    inv = db.execute("INSERT INTO lan_invites (edition, team_id, token_hash, label) "
                     "VALUES (%s,%s,%s,%s)", (EDITION, sign_team, "a" * 64, "rifle"))
    db.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, invite_id) "
               "VALUES (%s,%s,%s,%s,%s)", (EDITION, sign_team, JOINER, "one", inv))
    with pytest.raises(pymysql.err.IntegrityError):
        db.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, "
                   "invite_id) VALUES (%s,%s,%s,%s,%s)", (EDITION, sign_team, LATE, "two", inv))


def test_the_same_steam_id_cannot_join_twice(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, JOINER, "joiner")
    assert accept(client, token, steam=STEAM_A).status_code == 400
    assert rows("SELECT id FROM lan_players WHERE discord_id=%s", JOINER) == []


# ── one Steam account per edition (0027) ─────────────────────────────────
ACCOUNT_ID64 = str(registration.STEAM_ID64_BASE + 11111 * 2 + 1)   # STEAM_A


@pytest.mark.parametrize("spelling", ["STEAM_1:1:11111", ACCOUNT_ID64])
def test_one_steam_account_per_edition_whatever_the_spelling(spelling):
    t = make_team("Alpha")
    make_player(t, "one", STEAM_A, CAPTAIN)
    with pytest.raises(pymysql.err.IntegrityError) as e:
        make_player(t, "two", spelling, JOINER)
    assert "uq_lan_players_edition_steam" in str(e.value)


def test_the_steam_key_column_matches_the_app():
    t = make_team("Alpha")
    for i, v in enumerate(["STEAM_0:1:11111", "STEAM_1:0:22222",
                           str(registration.STEAM_ID64_BASE + 33333 * 2)]):
        make_player(t, f"p{i}", v, CAPTAIN + i)
    got = {r["steam_id"]: r["steam_key"] for r in rows("SELECT steam_id, steam_key FROM lan_players")}
    assert len(got) == 3
    assert got == {v: registration.steam_key(v) for v in got}


def test_unparseable_and_missing_ids_never_collide():
    t = make_team("Alpha")
    make_player(t, "a", None, CAPTAIN)
    make_player(t, "b", None, JOINER)
    make_player(t, "c", "typo", LATE)
    assert one("SELECT COUNT(*) AS n FROM lan_players WHERE steam_key IS NULL")["n"] == 3


def test_the_same_account_may_play_in_two_editions():
    make_player(make_team("Alpha"), "now", STEAM_A, CAPTAIN)
    make_player(make_team("Past", edition=OTHER_EDITION), "then", "STEAM_1:1:11111", CAPTAIN,
                edition=OTHER_EDITION)


def test_the_duplicate_check_runs_and_counts_what_it_read():
    make_player(make_team("Alpha"), "one", STEAM_A, CAPTAIN)
    sql = (MIG.parent / "tools" / "check_duplicate_steam_ids.sql").read_text(encoding="utf-8")
    body = "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("--")).strip().rstrip(";")
    got = rows(body)
    assert [r["what"] for r in got] == ["rows examined"] and got[0]["n"] == 1


# ── limits counted and written in one transaction ─────────────────────────
def _with(monkeypatch, edition, **kw):
    import sys
    from dataclasses import replace
    s = replace(edition, **kw)
    for name, mod in list(sys.modules.items()):
        if name.startswith("app") and getattr(mod, "settings", None) is edition:
            monkeypatch.setattr(mod, "settings", s)


def test_the_team_cap_insert_runs_on_mysql_and_holds(client, edition, monkeypatch):
    _with(monkeypatch, edition, team_cap=1)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    monkeypatch.setattr(registration, "team_cap_reached", lambda: False)
    sign_in(client, JOINER, "other")
    r = register(client, name="Beta", steam=STEAM_B)
    assert r.status_code == 400 and "full" in r.text
    assert one("SELECT COUNT(*) AS n FROM lan_teams")["n"] == 1


def _registered(name, approved=False, sent_back=False):
    tid = db.execute(
        "INSERT INTO lan_teams (edition, name, tag, registered_by, registered_at, approved_at) "
        "VALUES (%s,%s,%s,%s,NOW(),%s)",
        (EDITION, name, name[:3].upper(), CAPTAIN, "2027-01-02 00:00:00" if approved else None))
    if sent_back:
        db.execute("INSERT INTO lan_admin_audit (actor, action, target, old_value, new_value) "
                   "VALUES (%s, 'team_unapprove', %s, 'approved', 'pending: roster')",
                   (STAFF, f"team:{tid}"))
    return tid


def _approve(tid):
    db.execute_all([*registration.team_cap_lock(), registration.approve_within_cap(tid, STAFF)])
    return one("SELECT approved_at FROM lan_teams WHERE id=%s", tid)["approved_at"] is not None


def test_the_approval_guard_reads_sent_back_itself_on_mysql(edition, monkeypatch):
    _with(monkeypatch, edition, team_cap=2)
    _registered("Alpha", approved=True)
    back = _registered("Bravo", sent_back=True)
    waiting = _registered("Charlie")
    assert not _approve(back)
    assert _approve(waiting)
    _with(monkeypatch, registration.settings, team_cap=3)
    assert _approve(back)                                  # control: with room it approves


def test_the_roster_room_insert_runs_on_mysql_and_holds(client, edition, monkeypatch):
    _with(monkeypatch, edition, roster_max=2)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    make_invite(client, "one")
    monkeypatch.setattr(registration, "roster_used", lambda _t: 0)
    r = post(client, "/register/invite", label="two")
    assert r.status_code == 400 and "roster is full" in r.text
    assert one("SELECT COUNT(*) AS n FROM lan_invites")["n"] == 1


# ── a held rename ────────────────────────────────────────────────────────
def _decide(c, tid, confirm, name="Bravo", tag="BRV"):
    data = dict(team_id=str(tid), pending_name=name, pending_tag=tag)
    if confirm:
        data["confirm"] = "1"
    return post(c, "/admin/registration/rename", **data)


def test_a_rename_is_held_then_confirmed_with_its_record(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    tid = one("SELECT id FROM lan_teams")["id"]
    assert post(client, "/register/team", name="Bravo", tag="BRV").status_code == 303
    t = one("SELECT name, tag, pending_name, pending_tag, pending_name_at FROM lan_teams")
    assert (t["name"], t["pending_name"], t["pending_tag"]) == ("Alpha", "Bravo", "BRV")
    assert t["pending_name_at"] is not None

    sign_in(client, STAFF, "staff")
    assert _decide(client, tid, True).status_code == 303
    t = one("SELECT name, tag, pending_name, pending_tag, pending_name_at FROM lan_teams")
    assert t == {"name": "Bravo", "tag": "BRV", "pending_name": None, "pending_tag": None,
                 "pending_name_at": None}
    a = rows("SELECT actor, action, target, old_value, new_value FROM lan_admin_audit")
    assert a == [{"actor": STAFF, "action": "team_rename_confirm", "target": f"team:{tid}",
                  "old_value": "Alpha [ALP]", "new_value": "Bravo [BRV]"}]


def test_a_rejected_rename_with_no_tag_matches_and_is_recorded(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    tid = one("SELECT id FROM lan_teams")["id"]
    post(client, "/register/team", name="Bravo", tag="")
    sign_in(client, STAFF, "staff")
    assert _decide(client, tid, False, tag="").status_code == 303
    t = one("SELECT name, tag, pending_name FROM lan_teams")
    assert t == {"name": "Alpha", "tag": "ALP", "pending_name": None}
    assert [r["action"] for r in rows("SELECT action FROM lan_admin_audit")] == ["team_rename_reject"]


def test_confirming_a_name_taken_since_leaves_no_record(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    tid = one("SELECT id FROM lan_teams")["id"]
    post(client, "/register/team", name="Bravo", tag="BRV")
    make_team("Bravo")
    sign_in(client, STAFF, "staff")
    assert _decide(client, tid, True).status_code == 409
    assert one("SELECT pending_name FROM lan_teams WHERE id=%s", tid)["pending_name"] == "Bravo"
    assert one("SELECT COUNT(*) AS n FROM lan_admin_audit")["n"] == 0


# ── Steam sign-in ────────────────────────────────────────────────────────
def test_a_registered_row_records_that_steam_proved_its_id(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    p = one("SELECT steam_id, steam_verified_at FROM lan_players WHERE discord_id=%s", CAPTAIN)
    assert p["steam_id"] == STEAM_A and p["steam_verified_at"] is not None


def test_a_typed_steamid_without_a_steam_sign_in_registers_nothing(client):
    sign_in(client, CAPTAIN, "cap")
    r = post(client, "/register", name="Alpha", tag="ALP", display_name="cap", steam_id=STEAM_A,
             accept_rules="1")
    assert r.status_code == 400
    assert rows("SELECT id FROM lan_teams") == []


def test_the_nonce_key_refuses_a_second_use_and_tells_case_apart():
    import time

    from app import steam_openid
    now = time.time()
    n = "2027-03-01T12:00:00ZaBcD"
    assert steam_openid.consume_nonce(n, now + 360, now) == "first_use"
    assert steam_openid.consume_nonce(n, now + 360, now) == "replayed"
    assert steam_openid.consume_nonce(n.lower(), now + 360, now) == "first_use"
    # past its window a nonce is forgotten, and not before
    assert steam_openid.consume_nonce("2027-03-01T12:00:01Zlater", now + 720, now + 400) == "first_use"
    assert [r["nonce"] for r in rows("SELECT nonce FROM lan_steam_openid_nonces")] ==         ["2027-03-01T12:00:01Zlater"]
