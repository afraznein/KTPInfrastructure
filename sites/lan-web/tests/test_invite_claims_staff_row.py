"""An invite accepted by a player staff already put on the roster takes that row
over instead of being refused or seating them twice; a player already on the
team is told so and the spare link is withdrawn; the captain's roster tells a
staff-added row from a signed-in one. Ids are made up."""
import pytest

from app import notify, registration
from app.routes import admin_routes
from test_team_registration import (ADMIN, CAPTAIN, NEW, OTHER, PLAYER, STEAM_B, STEAM_C,  # noqa: F401
                                    accept, cfg, make_invite, post, register, sdb, sign_in)


@pytest.fixture
def told(monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "notify_captains", lambda teams, msg: seen.append((teams, msg)) or True)
    return seen


@pytest.fixture
def team(client, sdb, cfg, monkeypatch, told):
    monkeypatch.setattr(admin_routes, "settings", registration.settings)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    return sdb.one("SELECT id FROM lan_teams")["id"]


def staff_add(client, team_id, steam, alias="added"):
    sign_in(client, ADMIN, "staff")
    r = post(client, "/admin/player/add", team_id=str(team_id), display_name=alias, steam_id=steam)
    assert r.status_code == 303, r.text
    sign_in(client, CAPTAIN, "cap")


def test_a_staff_added_player_who_accepts_an_invite_takes_over_their_row(client, sdb, team, told):
    staff_add(client, team, "0:0:22222")          # how staff type it; the player proves STEAM_1
    token = make_invite(client)
    staff_row = sdb.one("SELECT id FROM lan_players WHERE discord_id IS NULL")["id"]
    sign_in(client, PLAYER, "joiner")
    r = accept(client, token, steam="STEAM_1:0:22222", alias="joiner")
    assert r.status_code == 303, r.text
    assert sdb.count("lan_players", team_id=team) == 2      # the captain and the claimed row, no duplicate
    p = sdb.one("SELECT * FROM lan_players WHERE discord_id=?", PLAYER)
    inv = sdb.one("SELECT * FROM lan_invites")
    assert (p["id"], p["steam_id"], p["display_name"], p["invite_id"]) == \
        (staff_row, STEAM_B, "joiner", inv["id"])
    assert p["steam_verified_at"] and p["accepted_rules_at"]
    assert inv["accepted_by"] == PLAYER


def test_the_claim_is_only_for_the_same_team(client, sdb, team, cfg):
    t2 = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Other')", (NEW,))
    staff_add(client, t2, STEAM_B)
    token = make_invite(client)
    sign_in(client, PLAYER)
    assert accept(client, token, steam=STEAM_B).status_code == 400
    assert sdb.one("SELECT discord_id FROM lan_players WHERE team_id=?", t2)["discord_id"] is None
    assert sdb.one("SELECT accepted_at FROM lan_invites")["accepted_at"] is None


def test_a_different_steam_account_still_gets_a_new_row(client, sdb, team):
    staff_add(client, team, STEAM_B)
    token = make_invite(client)
    sign_in(client, PLAYER)
    assert accept(client, token, steam=STEAM_C).status_code == 303
    assert sdb.count("lan_players", team_id=team) == 3
    assert sdb.one("SELECT discord_id FROM lan_players WHERE steam_id=?", STEAM_B)["discord_id"] is None


def test_a_row_someone_signed_in_on_is_not_claimed(client, sdb, team):
    staff_add(client, team, STEAM_B)
    sdb.execute("UPDATE lan_players SET discord_id=? WHERE steam_id=?", (OTHER, STEAM_B))
    token = make_invite(client)
    sign_in(client, PLAYER)
    r = accept(client, token, steam=STEAM_B)
    assert r.status_code == 400 and "already on a roster" in r.text
    assert sdb.one("SELECT discord_id FROM lan_players WHERE steam_id=?", STEAM_B)["discord_id"] == OTHER


def test_a_player_already_on_this_team_is_told_and_the_link_is_withdrawn(client, sdb, team):
    token = make_invite(client)
    sign_in(client, PLAYER)
    assert accept(client, token).status_code == 303
    spare = make_invite_as_captain(client)
    sign_in(client, PLAYER)
    r = accept(client, spare, steam=STEAM_C)
    assert r.status_code == 409
    assert "already on this team" in r.text and "already on a" not in r.text
    inv = sdb.one("SELECT revoked_at, revoked_by, accepted_at FROM lan_invites ORDER BY id DESC LIMIT 1")
    assert inv["revoked_at"] and inv["revoked_by"] == PLAYER and inv["accepted_at"] is None
    assert sdb.count("lan_players", discord_id=PLAYER) == 1
    assert "do not need this invite" in client.get(f"/invite/{spare}").text


def test_a_player_on_another_team_keeps_the_old_refusal_and_the_link_lives(client, sdb, team):
    t2 = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Other')", (NEW,))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name) VALUES (?, ?, ?, 'x')",
                (NEW, t2, PLAYER))
    token = make_invite(client)
    sign_in(client, PLAYER)
    r = accept(client, token)
    assert r.status_code == 400 and "already on a" in r.text
    assert sdb.one("SELECT revoked_at FROM lan_invites")["revoked_at"] is None


def make_invite_as_captain(client):
    sign_in(client, CAPTAIN, "cap")
    return make_invite(client, label="spare")


def test_the_accepted_invite_dm_links_the_captains_page(client, sdb, team, told):
    token = make_invite(client)
    sign_in(client, PLAYER)
    assert accept(client, token).status_code == 303
    [(teams, msg)] = told
    assert teams == [team] and "/register?src=discord" in msg


def test_the_captains_roster_marks_a_staff_added_row_as_not_signed_in(client, sdb, team):
    staff_add(client, team, STEAM_B, alias="walkin")
    page = client.get("/register").text
    row = page.split(">walkin<", 1)[1].split("</li>", 1)[0]
    assert "added by staff, not signed in" in row and ">confirmed<" not in row
    cap = page.split(">cap<", 1)[1].split("</li>", 1)[0]
    assert ">confirmed<" in cap


def test_the_staff_add_form_points_at_invite_links(client, sdb, team):
    from pathlib import Path
    html = (Path(admin_routes.__file__).resolve().parents[1] / "templates" / "admin_rosters.html") \
        .read_text(encoding="utf-8")
    form = html.split("url_for('admin_player_add')", 1)[1].split("</form>", 1)[0]
    assert "Use Make invite link for players who sign in themselves." in form


def test_a_row_claimed_in_between_leaves_the_link_unspent(client, sdb, team, monkeypatch):
    staff_add(client, team, STEAM_B)
    token = make_invite(client)
    row = sdb.one("SELECT id, steam_id FROM lan_players WHERE discord_id IS NULL")
    real = registration.staff_row_for

    def raced(team_id, legacy):
        found = real(team_id, legacy)
        sdb.execute("UPDATE lan_players SET discord_id=? WHERE id=?", (OTHER, row["id"]))
        return found
    monkeypatch.setattr(registration, "staff_row_for", raced)
    sign_in(client, PLAYER)
    assert accept(client, token, steam=STEAM_B).status_code == 410
    assert sdb.one("SELECT accepted_at FROM lan_invites")["accepted_at"] is None
    assert sdb.count("lan_players", discord_id=PLAYER) == 0
