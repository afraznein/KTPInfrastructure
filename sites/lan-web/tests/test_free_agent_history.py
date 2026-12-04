"""Roster history beside a free agent: on their own listing page and on the staff
placement view, never on the public list. SteamIDs and Discord ids are synthetic."""
from dataclasses import replace

import httpx
import pytest

from app import auth, config, db, free_agents, registration, roster_history
from app.routes import free_agent_routes, public, registration_routes
from conftest import prove_steam
from test_free_agents import FA_SCHEMA, list_me
from test_roster_history import ID64_B, League, URL, seat
from test_team_registration import ADMIN, NEW, OLD, PLAYER, STEAM_B, SqliteDB, sign_in


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    s.conn.executescript(FA_SCHEMA)
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    s = replace(config.settings, edition=NEW, registration_enabled=True, registration_closes="",
                roster_max=10, team_cap=None, entry_fee="", admin_discord_ids=frozenset({ADMIN}),
                league_history_url=URL, league_history_secret="test-secret")
    for mod in (auth, registration, registration_routes, public, free_agents,
                free_agent_routes, roster_history):
        monkeypatch.setattr(mod, "settings", s)
    return s


@pytest.fixture(autouse=True)
def fresh_cache():
    roster_history.reset_cache()
    yield
    roster_history.reset_cache()


@pytest.fixture
def league(monkeypatch):
    return League(monkeypatch)


@pytest.fixture
def listed(client, sdb, cfg, league):
    seat(sdb, OLD, "Last Year Squad", STEAM_B)
    league.known[ID64_B] = [{"season": 9, "team": "Echo", "division": "Gold"}]
    sign_in(client, PLAYER, "discordname")
    assert list_me(client, steam=STEAM_B).status_code == 303
    return sdb


def test_the_free_agent_sees_their_own_history_once_listed(client, listed):
    page = client.get("/free-agents/me").text
    assert "Your roster history" in page
    assert f"{OLD} Last Year Squad" in page and "S9 Echo Gold" in page
    assert "unavailable" not in page


def test_no_history_panel_before_there_is_a_listing(client, sdb, cfg, league):
    sign_in(client, PLAYER, "discordname")
    prove_steam(client, STEAM_B)
    page = client.get("/free-agents/me").text
    assert "Your roster history" not in page and "List me" in page   # control: the form rendered
    assert league.calls == []


def test_staff_see_each_free_agents_history_when_placing(client, listed):
    sign_in(client, ADMIN)
    page = client.get("/admin/free-agents").text
    assert "lonewolf" in page                                         # control: the row rendered
    assert f"{OLD} Last Year Squad" in page and "S9 Echo Gold" in page


def test_the_public_list_carries_no_history(client, listed):
    page = client.get("/free-agents").text
    assert "lonewolf" in page                                         # control: the listing is public
    assert "Last Year Squad" not in page and "Echo" not in page
    assert 'class="hist"' not in page


def test_the_public_list_never_asks_the_league(client, sdb, cfg, league, listed):
    before = len(league.calls)
    client.get("/free-agents")
    assert len(league.calls) == before


def test_a_league_outage_leaves_listing_and_placement_working(client, sdb, cfg, league):
    league.fault = httpx.ReadTimeout("slow")
    sign_in(client, PLAYER, "discordname")
    assert list_me(client, steam=STEAM_B).status_code == 303
    page = client.get("/free-agents/me")
    assert page.status_code == 200 and "League history is unavailable right now" in page.text
    sign_in(client, ADMIN)
    admin = client.get("/admin/free-agents")
    assert admin.status_code == 200 and "League history is unavailable right now" in admin.text
    assert "lonewolf" in admin.text
