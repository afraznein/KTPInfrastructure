"""Self check-in is for teams in the field: a registration staff have not approved
gets no receipt and stays out of the draft pool. Staff-added teams count as
approved, as they do everywhere else. Ids are synthetic."""
import pytest

from app.config import edition
from app.routes import checkin_routes
from conftest import sign_in
from test_checkin_window import PLAYER, checkin_writes, desk, open_desk, text  # noqa: F401  (fixture)
from test_team_registration import sdb  # noqa: F401  (fixture)

JSON = {"Accept": "application/json"}


@pytest.fixture
def pending(desk):
    """The desk's team as a registration nobody has approved."""
    ident = {"player_id": 7, "discord_id": PLAYER, "discord_name": "cap", "display_name": "Cap",
             "steam_id": "STEAM_0:1:1", "is_captain": 1, "team_id": 3, "team_name": "Tourist",
             "team_tag": "TRS", "seed": None, "registered_by": PLAYER, "approved_at": None}
    desk.rules.insert(0, ("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                          lambda p: ident if p[0] == PLAYER else None))
    return desk


@pytest.mark.parametrize("path", ["/checkin/me", "/checkin/team"])
def test_a_pending_team_cannot_check_in(client, pending, path):
    open_desk(pending)
    sign_in(client, PLAYER)
    r = client.post(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/checkin?pending=1")
    assert checkin_writes(pending) == []


@pytest.mark.parametrize("path", ["/checkin/me", "/checkin/team"])
def test_a_script_gets_a_403_for_a_pending_team(client, pending, path):
    open_desk(pending)
    sign_in(client, PLAYER)
    assert client.post(path, headers=JSON, follow_redirects=False).status_code == 403
    assert checkin_writes(pending) == []


def test_the_pending_player_is_told_why_and_offered_no_button(client, pending):
    open_desk(pending)
    sign_in(client, PLAYER)
    page = client.get("/checkin?pending=1")
    assert "awaiting staff approval" in text(page)
    assert "/checkin/me" not in page.text and "/checkin/team" not in page.text


@pytest.mark.parametrize("path", ["/checkin/me", "/checkin/team"])
def test_a_staff_added_team_still_checks_in(client, desk, path):
    open_desk(desk)                       # the desk fixture's team: registered_by NULL
    sign_in(client, PLAYER)
    assert client.post(path, follow_redirects=False).headers["location"].endswith("/checkin")
    assert checkin_writes(desk)


def test_an_approved_registration_checks_in(client, pending):
    pending.rules[0] = ("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                        lambda p: {"player_id": 7, "discord_id": PLAYER, "display_name": "Cap",
                                   "is_captain": 0, "team_id": 3, "team_name": "Tourist",
                                   "registered_by": PLAYER, "approved_at": "2027-01-01 00:00:00"})
    open_desk(pending)
    sign_in(client, PLAYER)
    assert client.post("/checkin/me", follow_redirects=False).headers["location"].endswith("/checkin")
    assert len(checkin_writes(pending)) == 1


def test_the_draft_pool_and_its_csv_hold_only_approved_teams(sdb):
    ed = edition()
    staff = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Staff added')", (ed,))
    ok = sdb.execute("INSERT INTO lan_teams (edition, name, registered_by, approved_at) "
                     "VALUES (?, 'Approved', 1, '2027-01-01')", (ed,))
    wait = sdb.execute("INSERT INTO lan_teams (edition, name, registered_by) VALUES (?, 'Waiting', 2)", (ed,))
    for team, name in ((staff, "walkin"), (ok, "approved"), (wait, "pending")):
        sdb.execute("INSERT INTO lan_players (edition, team_id, display_name, checked_in_at) "
                    "VALUES (?, ?, ?, '2027-01-01 10:00:00')", (ed, team, name))
    assert [r[0] for r in checkin_routes._draft_pool()] == ["approved", "walkin"]
