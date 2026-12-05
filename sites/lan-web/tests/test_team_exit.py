"""Withdrawing a team, leaving one, handing the captaincy over, and a pending
team's own page. Same SQLite harness as test_team_registration; ids are made up."""
import pytest

from app import registration, team_exit
from app.routes import public

from test_team_registration import (  # noqa: F401  (fixtures)
    ADMIN, CAPTAIN, NEW, OLD, OTHER, PLAYER, STEAM_B, STEAM_C,
    accept, cfg, make_invite, post, register, sdb, sign_in)

DRAW = """
CREATE TABLE lan_schedule (id INTEGER PRIMARY KEY AUTOINCREMENT, team_a_id INTEGER, team_b_id INTEGER);
CREATE TABLE lan_bracket (id INTEGER PRIMARY KEY AUTOINCREMENT, team_a_id INTEGER, team_b_id INTEGER);
CREATE TABLE lan_admins (discord_id INTEGER PRIMARY KEY, label TEXT);
"""


@pytest.fixture
def team(client, sdb, cfg, monkeypatch):
    """Captain plus one accepted player, signed in as the captain."""
    sdb.conn.executescript(DRAW)
    monkeypatch.setattr(team_exit, "settings", registration.settings)
    monkeypatch.setattr(public.sched, "team_schedule", lambda tid: [])
    monkeypatch.setattr(public.bkt, "team_bracket", lambda tid: [])
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token).status_code == 303
    sign_in(client, CAPTAIN, "cap")
    tid = sdb.one("SELECT id FROM lan_teams WHERE edition=%s", NEW)["id"]
    pid = sdb.one("SELECT id FROM lan_players WHERE discord_id=%s", PLAYER)["id"]
    return {"id": tid, "player": pid}


def _audit(sdb, action):
    return sdb.query_all("SELECT * FROM lan_admin_audit WHERE action=%s", (action,))


# ── withdraw ─────────────────────────────────────────────────────────────
def test_a_captain_withdraws_and_every_player_is_free(client, sdb, team):
    sdb.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=%s WHERE id=%s",
                (ADMIN, team["player"]))
    r = post(client, "/register/withdraw", confirm_name="Alpha")
    assert r.status_code == 303
    assert sdb.count("lan_teams", edition=NEW) == 0
    assert sdb.count("lan_players", edition=NEW) == 0
    assert sdb.count("lan_invites", edition=NEW) == 0
    (row,) = _audit(sdb, "team_withdraw")
    assert row["actor"] == CAPTAIN and row["target"] == f"team:{team['id']}"
    assert "joiner" in row["old_value"] and "paid 2027-01-02 10:00:00" in row["old_value"]
    sign_in(client, PLAYER, "joiner")
    assert register(client, name="Bravo", steam=STEAM_B).status_code == 303


def test_withdraw_needs_the_team_name_typed(client, sdb, team):
    r = post(client, "/register/withdraw", confirm_name="alpha")
    assert r.status_code == 400 and "type the team name" in r.text
    assert sdb.count("lan_teams", edition=NEW) == 1 and not _audit(sdb, "team_withdraw")


def test_a_player_cannot_withdraw_the_team(client, sdb, team):
    sign_in(client, PLAYER, "joiner")
    assert post(client, "/register/withdraw", confirm_name="Alpha").status_code == 403
    assert sdb.count("lan_teams", edition=NEW) == 1


@pytest.mark.parametrize("draw", [
    "UPDATE lan_teams SET seed=3 WHERE id=%s",
    "INSERT INTO lan_schedule (team_a_id, team_b_id) VALUES (%s, 999)",
    "INSERT INTO lan_bracket (team_a_id, team_b_id) VALUES (999, %s)",
])
def test_a_team_in_the_draw_is_left_to_staff(client, sdb, team, draw):
    sdb.execute(draw, (team["id"],))
    r = post(client, "/register/withdraw", confirm_name="Alpha")
    assert r.status_code == 400 and "Ask staff" in r.text
    assert sdb.count("lan_teams", edition=NEW) == 1


def test_withdraw_is_closed_with_registration(client, sdb, team, cfg):
    cfg(registration_enabled=False)
    assert post(client, "/register/withdraw", confirm_name="Alpha").status_code == 400
    assert sdb.count("lan_teams", edition=NEW) == 1


def test_withdraw_never_touches_last_edition(client, sdb, team):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, 'Alpha')", (OLD,))
    old = sdb.one("SELECT id FROM lan_teams WHERE edition=%s", OLD)["id"]
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain) "
                "VALUES (%s, %s, %s, 'cap', 1)", (OLD, old, CAPTAIN))
    assert post(client, "/register/withdraw", confirm_name="Alpha").status_code == 303
    assert sdb.count("lan_teams", edition=OLD) == 1 and sdb.count("lan_players", edition=OLD) == 1
    assert sdb.count("lan_teams", edition=NEW) == 0


def test_a_last_edition_captain_has_nothing_to_withdraw(client, sdb, cfg):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, 'Old')", (OLD,))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain) "
                "VALUES (%s, 1, %s, 'cap', 1)", (OLD, CAPTAIN))
    sign_in(client, CAPTAIN, "cap")
    assert post(client, "/register/withdraw", confirm_name="Old").status_code == 403
    assert post(client, "/register/captain", player_id="1").status_code == 403
    assert sdb.count("lan_teams", edition=OLD) == 1


# ── leave ────────────────────────────────────────────────────────────────
def test_a_player_leaves_and_the_paid_mark_is_logged(client, sdb, team):
    sdb.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=%s WHERE id=%s",
                (ADMIN, team["player"]))
    sign_in(client, PLAYER, "joiner")
    assert post(client, "/register/leave", confirm="1").status_code == 303
    assert sdb.count("lan_players", discord_id=PLAYER) == 0
    assert sdb.count("lan_players", discord_id=CAPTAIN) == 1
    (row,) = _audit(sdb, "player_leave")
    assert row["actor"] == PLAYER and row["target"] == f"player:{team['player']}"
    assert row["old_value"].startswith(f"team:{team['id']} joiner / {STEAM_B}")
    assert "paid 2027-01-02 10:00:00" in row["old_value"]


def test_leaving_needs_the_box_ticked(client, sdb, team):
    sign_in(client, PLAYER, "joiner")
    assert post(client, "/register/leave").status_code == 400
    assert sdb.count("lan_players", discord_id=PLAYER) == 1


def test_a_captain_must_hand_over_before_leaving(client, sdb, team):
    r = post(client, "/register/leave", confirm="1")
    assert r.status_code == 400 and "Hand the captaincy" in r.text
    assert sdb.count("lan_players", discord_id=CAPTAIN) == 1 and not _audit(sdb, "player_leave")


def test_someone_on_no_roster_cannot_leave(client, sdb, team):
    sign_in(client, OTHER, "other")
    assert post(client, "/register/leave", confirm="1").status_code == 403


def test_leave_is_closed_with_registration(client, sdb, team, cfg):
    cfg(registration_enabled=False)
    sign_in(client, PLAYER, "joiner")
    assert post(client, "/register/leave", confirm="1").status_code == 400
    assert sdb.count("lan_players", discord_id=PLAYER) == 1


# ── captain removes a player ──────────────────────────────────────────────
def test_a_captain_removes_a_paid_player_and_the_mark_is_logged(client, sdb, team):
    sdb.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=%s WHERE id=%s",
                (ADMIN, team["player"]))
    r = post(client, "/register/player/remove", player_id=str(team["player"]))
    assert r.status_code == 303
    assert sdb.count("lan_players", discord_id=PLAYER) == 0
    (row,) = _audit(sdb, "player_remove")
    assert row["actor"] == CAPTAIN and row["target"] == f"player:{team['player']}"
    assert row["old_value"].startswith(f"team:{team['id']} joiner / {STEAM_B}")
    assert f"paid 2027-01-02 10:00:00 by {ADMIN}" in row["old_value"]
    assert row["new_value"] is None


def test_removing_an_unpaid_player_is_logged_too(client, sdb, team):
    assert post(client, "/register/player/remove", player_id=str(team["player"])).status_code == 303
    (row,) = _audit(sdb, "player_remove")
    assert "paid" not in row["old_value"]


def test_a_second_remove_logs_nothing(client, sdb, team):
    for _ in range(2):
        assert post(client, "/register/player/remove",
                    player_id=str(team["player"])).status_code == 303
    assert len(_audit(sdb, "player_remove")) == 1


def test_remove_refuses_the_captain_and_other_rosters(client, sdb, team):
    cap = sdb.one("SELECT id FROM lan_players WHERE discord_id=%s", CAPTAIN)["id"]
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, 'Bravo')", (NEW,))
    other = sdb.one("SELECT id FROM lan_teams WHERE name='Bravo'")["id"]
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, steam_id, display_name) "
                "VALUES (%s, %s, %s, %s, 'stranger')", (NEW, other, OTHER, STEAM_C))
    stranger = sdb.one("SELECT id FROM lan_players WHERE discord_id=%s", OTHER)["id"]
    for pid in (str(cap), str(stranger), "999", "x", ""):
        assert post(client, "/register/player/remove", player_id=pid).status_code == 303, pid
    assert sdb.count("lan_players", discord_id=CAPTAIN) == 1
    assert sdb.count("lan_players", discord_id=OTHER) == 1
    assert not _audit(sdb, "player_remove")


def test_a_player_cannot_remove_a_teammate(client, sdb, team):
    sign_in(client, PLAYER, "joiner")
    cap = sdb.one("SELECT id FROM lan_players WHERE discord_id=%s", CAPTAIN)["id"]
    assert post(client, "/register/player/remove", player_id=str(cap)).status_code == 403
    assert sdb.count("lan_players", edition=NEW) == 2 and not _audit(sdb, "player_remove")


def test_remove_is_closed_with_registration(client, sdb, team, cfg):
    cfg(registration_enabled=False)
    assert post(client, "/register/player/remove",
                player_id=str(team["player"])).status_code == 400
    assert sdb.count("lan_players", discord_id=PLAYER) == 1 and not _audit(sdb, "player_remove")


# ── hand over ────────────────────────────────────────────────────────────
def _captains(sdb, tid):
    return [r["discord_id"] for r in sdb.query_all(
        "SELECT discord_id FROM lan_players WHERE team_id=%s AND is_captain=1", (tid,))]


def test_a_captain_hands_over_and_can_then_leave(client, sdb, team):
    assert post(client, "/register/captain", player_id=str(team["player"])).status_code == 303
    assert _captains(sdb, team["id"]) == [PLAYER]
    (row,) = _audit(sdb, "captain_hand_over")
    assert (row["old_value"], row["new_value"]) == ("cap", "joiner")
    assert post(client, "/register/leave", confirm="1").status_code == 303
    assert _captains(sdb, team["id"]) == [PLAYER] and sdb.count("lan_players", team_id=team["id"]) == 1


def test_a_player_cannot_take_the_captaincy(client, sdb, team):
    sign_in(client, PLAYER, "joiner")
    assert post(client, "/register/captain", player_id=str(team["player"])).status_code == 403
    assert _captains(sdb, team["id"]) == [CAPTAIN]


def test_hand_over_refuses_someone_off_the_team(client, sdb, team):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, 'Bravo')", (NEW,))
    other = sdb.one("SELECT id FROM lan_teams WHERE name='Bravo'")["id"]
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, steam_id, display_name) "
                "VALUES (%s, %s, %s, %s, 'stranger')", (NEW, other, OTHER, STEAM_C))
    stranger = sdb.one("SELECT id FROM lan_players WHERE discord_id=%s", OTHER)["id"]
    for pid in (str(stranger), "999", "x", ""):
        r = post(client, "/register/captain", player_id=pid)
        assert r.status_code == 400, pid
    assert _captains(sdb, team["id"]) == [CAPTAIN] and _captains(sdb, other) == []
    assert not _audit(sdb, "captain_hand_over")


def test_hand_over_refuses_a_player_with_no_discord_link(client, sdb, team):
    sdb.execute("INSERT INTO lan_players (edition, team_id, steam_id, display_name) "
                "VALUES (%s, %s, %s, 'staff added')", (NEW, team["id"], STEAM_C))
    pid = sdb.one("SELECT id FROM lan_players WHERE display_name='staff added'")["id"]
    assert post(client, "/register/captain", player_id=str(pid)).status_code == 400
    assert _captains(sdb, team["id"]) == [CAPTAIN]


def test_hand_over_refuses_last_editions_teammate(client, sdb, team):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, 'Alpha')", (OLD,))
    old = sdb.one("SELECT id FROM lan_teams WHERE edition=%s", OLD)["id"]
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name) "
                "VALUES (%s, %s, %s, 'old mate')", (OLD, old, OTHER))
    pid = sdb.one("SELECT id FROM lan_players WHERE edition=%s", OLD)["id"]
    assert post(client, "/register/captain", player_id=str(pid)).status_code == 400
    assert _captains(sdb, team["id"]) == [CAPTAIN] and _captains(sdb, old) == []


def test_the_captain_page_offers_each_way_out(client, sdb, team):
    page = client.get("/register").text
    assert "/register/captain" in page and "/register/withdraw" in page
    assert "/register/leave" not in page
    sign_in(client, PLAYER, "joiner")
    page = client.get("/register").text
    assert "/register/leave" in page and "/register/withdraw" not in page


# ── G7: a pending team's own page ────────────────────────────────────────
def test_a_pending_teams_own_players_see_its_page(client, sdb, team):
    for who in (CAPTAIN, PLAYER):
        sign_in(client, who)
        r = client.get(f"/team/{team['id']}")
        assert r.status_code == 200, who
        assert "Awaiting staff approval" in r.text and "joiner" in r.text


def test_the_nav_link_on_an_event_page_opens(client, sdb, team):
    page = client.get(f"/team/{team['id']}").text
    assert f'/team/{team["id"]}" title="Your team' in page


def test_a_pending_team_stays_hidden_from_everyone_else(client, sdb, team):
    sign_in(client, OTHER, "other")
    assert client.get(f"/team/{team['id']}").status_code == 404
    client.cookies.clear()
    assert client.get(f"/team/{team['id']}").status_code == 404


def test_staff_can_open_a_pending_team(client, sdb, team):
    sign_in(client, ADMIN, "staff")
    assert client.get(f"/team/{team['id']}").status_code == 200


def test_an_approved_team_is_public_and_not_marked_pending(client, sdb, team):
    sdb.execute("UPDATE lan_teams SET approved_at='2027-01-03' WHERE id=%s", (team["id"],))
    client.cookies.clear()
    r = client.get(f"/team/{team['id']}")
    assert r.status_code == 200 and "Awaiting staff approval" not in r.text


def test_a_past_editions_team_page_is_not_reopened(client, sdb, team):
    sdb.execute("INSERT INTO lan_teams (edition, name, registered_by) VALUES (%s, 'Gone', %s)",
                (OLD, CAPTAIN))
    old = sdb.one("SELECT id FROM lan_teams WHERE edition=%s", OLD)["id"]
    assert client.get(f"/team/{old}").status_code == 404


def test_a_hand_over_racing_the_new_captains_exit_leaves_the_old_captain(client, sdb, team):
    """The route checked the incoming player, then they left before the write."""
    incoming = sdb.one("SELECT id, display_name FROM lan_players WHERE id=%s", team["player"])
    outgoing = sdb.one("SELECT id, display_name FROM lan_players WHERE discord_id=%s", CAPTAIN)
    sdb.execute("DELETE FROM lan_players WHERE id=%s", (team["player"],))
    req = type("R", (), {"session": {"discord_id": CAPTAIN, "discord_name": "cap"}})()
    team_exit.hand_over(req, team["id"], outgoing, incoming)
    assert _captains(sdb, team["id"]) == [CAPTAIN]
    assert not _audit(sdb, "captain_hand_over")
