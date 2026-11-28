"""Free agents end to end, through the real routes, against SQLite with the keys
the migrations declare. Discord ids and SteamIDs here are synthetic."""
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import auth, config, db, free_agents, registration
from app.routes import free_agent_routes, public, registration_routes
from test_team_registration import (ADMIN, CAPTAIN, NEW, OLD, OTHER, PLAYER, STEAM_A,
                                    STEAM_B, STEAM_C, SqliteDB, post, register, sign_in)

MIG = Path(__file__).resolve().parent.parent / "migrations"

FA_SCHEMA = """
CREATE TABLE lan_free_agents (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, discord_id INTEGER NOT NULL,
  discord_name TEXT, display_name TEXT NOT NULL, steam_id TEXT NOT NULL,
  show_steam INTEGER NOT NULL DEFAULT 0, role TEXT NOT NULL, experience TEXT, availability TEXT,
  notes TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT,
  UNIQUE (edition, discord_id));
"""


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    s.conn.executescript(FA_SCHEMA)
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    def apply(**kw):
        base = dict(edition=NEW, registration_enabled=True, registration_closes="",
                    roster_max=10, team_cap=None, entry_fee="",
                    admin_discord_ids=frozenset({ADMIN}))
        s = replace(config.settings, **{**base, **kw})
        for mod in (auth, registration, registration_routes, public, free_agents,
                    free_agent_routes):
            monkeypatch.setattr(mod, "settings", s)
    apply()
    return apply


def list_me(c, steam=STEAM_B, alias="lonewolf", **extra):
    data = dict(display_name=alias, steam_id=steam, role="Sniper",
                experience="three seasons", availability="weeknights ET",
                notes="Happy to play anything.\r\n\r\n\r\nHave a mic.")
    data.update(extra)
    return post(c, "/free-agents/me", **data)


@pytest.fixture
def listed(client, sdb, cfg):
    sign_in(client, PLAYER, "discordname")
    assert list_me(client).status_code == 303
    return sdb.one("SELECT * FROM lan_free_agents")


@pytest.fixture
def team_id(client, sdb, cfg):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    return sdb.one("SELECT id FROM lan_teams")["id"]


# ── auth ─────────────────────────────────────────────────────────────────
def test_the_form_sends_a_stranger_to_sign_in(client, sdb, cfg):
    r = client.get("/free-agents/me", follow_redirects=False)
    assert r.status_code == 303 and "/login?next=/free-agents/me" in r.headers["location"]


@pytest.mark.parametrize("path", ["/free-agents/me", "/free-agents/me/withdraw"])
def test_every_player_write_needs_a_signed_in_user(client, sdb, cfg, path):
    assert post(client, path, display_name="x", steam_id=STEAM_B, role="Sniper").status_code == 401
    assert sdb.count("lan_free_agents") == 0


@pytest.mark.parametrize("path", ["/admin/free-agents", "/admin/free-agents/place",
                                  "/admin/free-agents/remove"])
def test_staff_routes_refuse_a_signed_in_non_admin(client, sdb, cfg, listed, path):
    sign_in(client, OTHER)
    r = client.get(path) if path == "/admin/free-agents" else \
        post(client, path, agent_id=str(listed["id"]), team_id="1")
    assert r.status_code == 403
    assert sdb.count("lan_free_agents") == 1


# ── listing ──────────────────────────────────────────────────────────────
def test_a_signed_in_player_lists_themselves(client, sdb, cfg, listed):
    assert (listed["edition"], listed["discord_id"], listed["display_name"], listed["role"]) == \
        (NEW, PLAYER, "lonewolf", "Sniper")
    assert listed["steam_id"] == STEAM_B and listed["show_steam"] == 0
    assert listed["notes"] == "Happy to play anything.\n\nHave a mic."
    assert "lonewolf" in client.get("/free-agents").text


def test_the_form_says_beside_notes_that_everything_is_public(client, sdb, cfg):
    sign_in(client, PLAYER)
    page = client.get("/free-agents/me").text
    assert "Everything you enter here is shown publicly" in page
    notes_field = page[page.index('<label for="notes">'):page.index("</textarea>")]
    assert "Shown publicly." in notes_field


def test_a_listing_needs_a_role_from_the_list_and_a_valid_steamid(client, sdb, cfg):
    sign_in(client, PLAYER)
    assert list_me(client, role="Medic").status_code == 400
    r = list_me(client, steam="STEAM_0:2:1")
    assert r.status_code == 400 and "STEAM_X:Y:Z" in r.text
    assert sdb.count("lan_free_agents") == 0


def test_listing_is_off_until_registration_is_switched_on(client, sdb, cfg):
    cfg(registration_enabled=False)
    sign_in(client, PLAYER)
    r = list_me(client)
    assert r.status_code == 400 and "not open" in r.text
    assert sdb.count("lan_free_agents") == 0


def test_a_player_already_on_a_roster_cannot_list(client, sdb, cfg, team_id):
    r = list_me(client, steam=STEAM_C)          # the captain
    assert r.status_code == 400 and "already on a" in r.text
    assert sdb.count("lan_free_agents") == 0


def test_a_steamid_already_on_a_roster_is_refused(client, sdb, cfg, team_id):
    sign_in(client, PLAYER)
    assert list_me(client, steam=STEAM_A).status_code == 400


# ── public fields ────────────────────────────────────────────────────────
def test_the_public_list_shows_the_ruled_fields_and_hides_the_steamid(client, sdb, cfg, listed):
    client.cookies.clear()
    page = client.get("/free-agents").text
    for shown in ("lonewolf", "Sniper", "three seasons", "weeknights ET", "Have a mic."):
        assert shown in page
    assert STEAM_B not in page and str(PLAYER) not in page
    row = free_agents.public_list()[0]
    assert row["steam_id"] is None and "discord_id" not in row


def test_the_steamid_is_public_only_when_the_player_opts_in(client, sdb, cfg):
    sign_in(client, PLAYER)
    assert list_me(client, show_steam="1").status_code == 303
    client.cookies.clear()
    assert STEAM_B in client.get("/free-agents").text


def test_notes_are_escaped_not_rendered(client, sdb, cfg):
    sign_in(client, PLAYER)
    assert list_me(client, notes="<script>alert(1)</script>").status_code == 303
    page = client.get("/free-agents").text
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


# ── edit / withdraw ──────────────────────────────────────────────────────
def test_a_player_edits_their_listing_in_place(client, sdb, cfg, listed):
    assert list_me(client, alias="renamed", role="Rifle", show_steam="1").status_code == 303
    assert sdb.count("lan_free_agents") == 1
    row = sdb.one("SELECT display_name, role, show_steam, updated_at FROM lan_free_agents")
    assert (row["display_name"], row["role"], row["show_steam"]) == ("renamed", "Rifle", 1)
    assert row["updated_at"]


def test_withdrawing_takes_the_player_off_the_list(client, sdb, cfg, listed):
    assert post(client, "/free-agents/me/withdraw").status_code == 303
    assert sdb.count("lan_free_agents") == 0
    assert "lonewolf" not in client.get("/free-agents").text


def test_withdrawing_still_works_once_registration_closes(client, sdb, cfg, listed):
    cfg(registration_closes="2020-01-01T00:00:00+00:00")
    assert list_me(client, alias="late edit").status_code == 400
    assert post(client, "/free-agents/me/withdraw").status_code == 303
    assert sdb.count("lan_free_agents") == 0


def test_withdrawing_touches_only_your_own_listing(client, sdb, cfg, listed):
    sign_in(client, OTHER)
    assert list_me(client, steam=STEAM_C, alias="other").status_code == 303
    assert post(client, "/free-agents/me/withdraw").status_code == 303
    assert sdb.count("lan_free_agents", discord_id=PLAYER) == 1
    assert sdb.count("lan_free_agents", discord_id=OTHER) == 0


# ── staff placement ──────────────────────────────────────────────────────
def test_placing_a_free_agent_seats_them_confirmed_and_removes_the_listing(
        client, sdb, cfg, team_id, listed):
    sign_in(client, ADMIN, "staff")
    assert "lonewolf" in client.get("/admin/free-agents").text
    r = post(client, "/admin/free-agents/place", agent_id=str(listed["id"]),
             team_id=str(team_id), is_sub="1")
    assert r.status_code == 303
    assert sdb.count("lan_free_agents") == 0
    p = sdb.one("SELECT * FROM lan_players WHERE discord_id=?", PLAYER)
    assert (p["team_id"], p["edition"], p["steam_id"], p["display_name"], p["is_captain"],
            p["is_sub"], p["invite_id"]) == (team_id, NEW, STEAM_B, "lonewolf", 0, 1, None)
    a = sdb.one("SELECT * FROM lan_admin_audit")
    assert (a["action"], a["target"], a["actor"]) == ("free_agent_place", f"team:{team_id}", ADMIN)
    assert "lonewolf" not in client.get("/free-agents").text
    csv = client.get("/admin/registration.csv").text
    assert any(",sub,confirmed,lonewolf," in line for line in csv.split("\n"))


def test_placement_refuses_a_full_team(client, sdb, cfg, team_id, listed):
    cfg(roster_max=1)
    sign_in(client, ADMIN)
    post(client, "/admin/free-agents/place", agent_id=str(listed["id"]), team_id=str(team_id))
    assert sdb.count("lan_free_agents") == 1 and sdb.count("lan_players") == 1
    assert sdb.count("lan_admin_audit") == 0
    assert "no free seat" in client.get("/admin/free-agents").text


def test_a_player_who_joins_by_invite_drops_off_the_list(client, sdb, cfg, team_id, listed):
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, steam_id) "
                "VALUES (?,?,?, 'lonewolf', ?)", (NEW, team_id, PLAYER, STEAM_B))
    assert free_agents.public_list() == []
    sign_in(client, ADMIN)
    post(client, "/admin/free-agents/place", agent_id=str(listed["id"]), team_id=str(team_id))
    assert sdb.count("lan_players", discord_id=PLAYER) == 1


def test_staff_remove_a_listing_and_it_is_recorded(client, sdb, cfg, listed):
    sign_in(client, ADMIN)
    assert post(client, "/admin/free-agents/remove", agent_id=str(listed["id"])).status_code == 303
    assert sdb.count("lan_free_agents") == 0
    a = sdb.one("SELECT action, target, old_value FROM lan_admin_audit")
    assert a == {"action": "free_agent_remove", "target": f"free_agent:{listed['id']}",
                 "old_value": "lonewolf"}


# ── edition scope ────────────────────────────────────────────────────────
def test_another_editions_free_agents_are_invisible(client, sdb, cfg):
    sdb.execute("INSERT INTO lan_free_agents (edition, discord_id, display_name, steam_id, role) "
                "VALUES (?,?, 'lastyear', ?, 'Rifle')", (OLD, OTHER, STEAM_C))
    assert "lastyear" not in client.get("/free-agents").text
    sign_in(client, ADMIN)
    assert "lastyear" not in client.get("/admin/free-agents").text


def test_last_editions_listing_does_not_block_or_get_edited_by_this_one(client, sdb, cfg):
    sdb.execute("INSERT INTO lan_free_agents (edition, discord_id, display_name, steam_id, role) "
                "VALUES (?,?, 'old me', ?, 'Rifle')", (OLD, PLAYER, STEAM_B))
    sign_in(client, PLAYER)
    assert list_me(client).status_code == 303
    assert sdb.count("lan_free_agents", edition=OLD, display_name="old me") == 1
    assert post(client, "/free-agents/me/withdraw").status_code == 303
    assert sdb.count("lan_free_agents", edition=OLD) == 1


def test_staff_cannot_place_into_or_from_another_edition(client, sdb, cfg, listed):
    old_team = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Old')", (OLD,))
    old_fa = sdb.execute("INSERT INTO lan_free_agents (edition, discord_id, display_name, steam_id, "
                         "role) VALUES (?,?, 'x', ?, 'Rifle')", (OLD, OTHER, STEAM_C))
    sign_in(client, ADMIN)
    post(client, "/admin/free-agents/place", agent_id=str(listed["id"]), team_id=str(old_team))
    new_team = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'New')", (NEW,))
    post(client, "/admin/free-agents/place", agent_id=str(old_fa), team_id=str(new_team))
    post(client, "/admin/free-agents/remove", agent_id=str(old_fa))
    assert sdb.count("lan_players") == 0 and sdb.count("lan_free_agents") == 2
    assert sdb.count("lan_admin_audit") == 0


def test_the_migration_declares_the_keys_the_tests_rely_on():
    path = MIG / "0022_free_agents.sql"
    sql = path.read_text(encoding="utf-8")
    assert "UNIQUE KEY uq_lan_free_agents_edition_discord (edition, discord_id)" in sql
    assert re.search(r"show_steam\s+TINYINT\(1\) NOT NULL DEFAULT 0", sql)
    assert b"\r" not in path.read_bytes()
