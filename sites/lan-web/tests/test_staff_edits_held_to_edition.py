"""Staff roster edits act on this edition's rows only. A Philly id posted while
Denver runs (a tab left open, a replayed form) changes nothing. SQLite stand-in."""
import pytest

from test_identity_fixes import audit, cfg, field, post, row, sdb, staff  # noqa: F401
from test_team_registration import ADMIN, OTHER, sign_in


def _past_team(sdb, field):
    return sdb.one("SELECT team_id FROM lan_players WHERE id=?", field["past"])["team_id"]


def test_a_past_editions_team_is_not_renamed(staff, sdb, field):
    tid = _past_team(sdb, field)
    assert post(staff, "/admin/team/edit", team_id=tid, name="hijacked").status_code == 303
    assert sdb.one("SELECT name FROM lan_teams WHERE id=?", tid)["name"] == "Blue"
    assert audit(sdb) == []


def test_a_past_editions_team_is_not_deleted_and_its_roster_survives(staff, sdb, field):
    tid = _past_team(sdb, field)
    assert post(staff, "/admin/team/delete", team_id=tid).status_code == 303
    assert sdb.count("lan_teams", id=tid) == 1
    assert sdb.count("lan_players", id=field["past"]) == 1
    assert audit(sdb) == []


def test_a_past_editions_player_is_not_renamed_deleted_or_made_captain(staff, sdb, field):
    pid, tid = field["past"], _past_team(sdb, field)
    post(staff, "/admin/player/edit", player_id=pid, display_name="hijacked")
    post(staff, "/admin/player/delete", player_id=pid)
    post(staff, "/admin/player/captain", team_id=tid, player_id=pid)
    p = row(sdb, pid)
    assert p["display_name"] == "past" and not p["is_captain"]
    assert audit(sdb) == []


def test_this_editions_team_is_still_renamed(staff, sdb, field):
    assert post(staff, "/admin/team/edit", team_id=field["blue"], name="Blue2").status_code == 303
    assert sdb.one("SELECT name FROM lan_teams WHERE id=?", field["blue"])["name"] == "Blue2"


def test_a_scheduled_team_answers_400_not_a_raw_500(staff, sdb, field):
    sdb.conn.executescript("""
        CREATE TABLE lan_schedule (id INTEGER PRIMARY KEY, team_a_id INTEGER, team_b_id INTEGER,
          FOREIGN KEY (team_a_id) REFERENCES lan_teams (id),
          FOREIGN KEY (team_b_id) REFERENCES lan_teams (id));""")
    sdb.conn.execute("INSERT INTO lan_schedule (team_a_id, team_b_id) VALUES (?, ?)",
                     (field["blue"], field["blue"]))
    import pymysql
    import sqlite3
    from app import db
    real = db.execute_all

    def as_mysql(stmts):  # SQLite's FK error is not pymysql's; translate it
        try:
            return real(stmts)
        except sqlite3.IntegrityError as e:
            raise pymysql.err.IntegrityError(1451, str(e))

    db.execute_all = as_mysql
    try:
        r = post(staff, "/admin/team/delete", team_id=field["blue"])
    finally:
        db.execute_all = real
    assert r.status_code == 400 and "schedule" in r.text
    assert sdb.count("lan_teams", id=field["blue"]) == 1


def test_deleting_a_paid_player_keeps_the_paid_mark_in_the_record(staff, sdb, field):
    sdb.conn.execute("UPDATE lan_players SET paid_at='2027-01-01 00:00:00' WHERE id=?",
                     (field["one"],))
    assert post(staff, "/admin/player/delete", player_id=field["one"]).status_code == 303
    [(_, action, _, old, _)] = audit(sdb)
    assert action == "player_delete" and "paid 2027-01-01" in old


def test_deleting_a_team_notes_which_players_had_paid(staff, sdb, field):
    sdb.conn.execute("UPDATE lan_players SET paid_at='2027-01-02 00:00:00' WHERE id=?",
                     (field["one"],))
    post(staff, "/admin/team/delete", team_id=field["blue"])
    [(_, action, _, old, _)] = audit(sdb)
    assert action == "team_delete" and "one (paid 2027-01-02" in old


def test_an_unpaid_delete_says_nothing_about_payment(staff, sdb, field):
    sdb.conn.execute("UPDATE lan_players SET paid_at=NULL WHERE id=?", (field["one"],))
    post(staff, "/admin/player/delete", player_id=field["one"])
    [(_, _, _, old, _)] = audit(sdb)
    assert "paid" not in old


# ── /team/<id>.ics follows the team page's visibility ────────────────────
@pytest.fixture
def pending(sdb, field):
    sdb.conn.execute("UPDATE lan_teams SET registered_by=1 WHERE id=?", (field["blue"],))
    return field["blue"]


def test_a_pending_teams_calendar_is_404_to_the_public(client, sdb, pending):
    client.cookies.clear()
    assert client.get(f"/team/{pending}.ics").status_code == 404


def test_a_pending_teams_calendar_is_404_to_a_stranger(client, sdb, pending):
    sign_in(client, OTHER)
    assert client.get(f"/team/{pending}.ics").status_code == 404


def test_staff_still_get_a_pending_teams_calendar(client, sdb, pending, monkeypatch):
    from app import ics
    monkeypatch.setattr(ics, "team_feed", lambda tid, name: f"CAL {name}")
    sign_in(client, ADMIN)
    r = client.get(f"/team/{pending}.ics")
    assert r.status_code == 200 and "CAL =Blue=" in r.text


def test_a_past_editions_calendar_is_404(client, sdb, field):
    client.cookies.clear()
    assert client.get(f"/team/{_past_team(sdb, field)}.ics").status_code == 404
