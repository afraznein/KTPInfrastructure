"""A team is checked in once every starter is here or its captain confirms it, on
the board, the desk and the run sheet; staff can tick a whole team at once."""
import datetime

import pytest

from app import checkin
from app.config import edition
from app.routes import admin_routes, checkin_routes
from test_event_tables_per_edition import lite  # noqa: F401  (fixture)
from conftest import sign_in

STAFF = 900
HERE = "2027-07-16 18:00:00"


def p(here, sub=0):
    return {"is_sub": sub, "checked_in_at": HERE if here else None}


@pytest.mark.parametrize("confirmed,players,want", [
    (None, [p(1), p(1), p(0, sub=1)], True),
    (None, [p(1), p(0), p(1, sub=1)], False),
    (HERE, [p(1), p(0)], True),
    (None, [], False),
    (None, [p(1, sub=1)], False),
])
def test_when_a_team_is_in(confirmed, players, want):
    assert checkin.roster_in({"checked_in_at": confirmed}, players) is want


def test_the_run_sheet_counts_ticked_starters():
    teams = [{"scheduled": False, "pending": False, "checked_in_at": None, "players": ps}
             for ps in ([p(1), p(0, sub=1)], [p(1), p(0)])]
    assert admin_routes.field_not_checked_in(teams, False) == 1


@pytest.fixture
def desk(client, lite, monkeypatch):  # noqa: F811
    tid = lite.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, 'Lima Beans')", (edition(),))
    for name, sub, here in (("Ana", 0, HERE), ("Bo", 0, None), ("Cy", 1, None)):
        lite.execute("INSERT INTO lan_players (edition, team_id, display_name, is_sub, checked_in_at) "
                        "VALUES (%s, %s, %s, %s, %s)", (edition(), tid, name, sub, here))
    lite.execute("INSERT INTO lan_admins (discord_id, label) VALUES (%s, 'staff')", (STAFF,))
    monkeypatch.setattr(checkin_routes, "_utc_now", lambda: datetime.datetime(2027, 7, 16, 19))
    lite.tid = tid
    return lite


def ticks(db):
    return {r["display_name"]: str(r["checked_in_at"] or "") for r in
            db.query_all("SELECT display_name, checked_in_at FROM lan_players WHERE team_id=%s", (db.tid,))}


def test_staff_tick_a_whole_team_and_the_first_time_stands(client, desk):
    sign_in(client, STAFF)
    assert "Whole team is here" in client.get("/checkin").text
    r = client.post("/admin/checkin/team", data={"team_id": desk.tid}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith(f"#team-{desk.tid}")
    got = ticks(desk)
    assert got["Ana"] == HERE and all(got.values())
    assert len(desk.query_all("SELECT 1 AS x FROM lan_admin_audit WHERE action='checkin_staff'")) == 2
    page = client.get("/checkin").text
    assert "Checked in all of Lima Beans: Bo and Cy." in page and "Whole team is here" not in page


def test_a_player_cannot_tick_a_team(client, desk):
    sign_in(client, 5)
    assert client.post("/admin/checkin/team", data={"team_id": desk.tid},
                       follow_redirects=False).status_code == 403
    assert ticks(desk)["Bo"] == ""


def test_the_public_board_says_checked_in_without_the_captain(client, desk):
    desk.execute("INSERT INTO lan_settings (k, v) VALUES (%s, '1')", (checkin_routes.open_key(),))
    before = client.get("/checkin").text
    assert "Lima Beans" in before and "CHECKED IN" not in before
    desk.execute("UPDATE lan_players SET checked_in_at=%s WHERE display_name='Bo'", (HERE,))
    assert "CHECKED IN" in client.get("/checkin").text
