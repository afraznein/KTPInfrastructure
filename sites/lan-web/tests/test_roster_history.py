"""Roster history beside a registration: past LAN teams from ktp_lan, league
stints from ktpleague.gg, and registration that keeps working when the league
cannot be read. SteamIDs and Discord ids are synthetic."""
from dataclasses import replace

import httpx
import pytest

from app import auth, config, registration, roster_history
from app.routes import public, registration_routes
from test_team_registration import (CAPTAIN, NEW, OLD, STEAM_A, STEAM_B, SqliteDB, post,
                                    register, sign_in)

ID64_A = registration.normalize_steam_id(STEAM_A).steam_id64
ID64_B = registration.normalize_steam_id(STEAM_B).steam_id64
URL = "https://league.invalid/api/internal/lan/player-history"


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(roster_history.db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    def apply(**kw):
        base = dict(edition=NEW, registration_enabled=True, registration_closes="",
                    roster_max=10, team_cap=None, entry_fee="", admin_discord_ids=frozenset(),
                    league_history_url=URL, league_history_secret="test-secret")
        s = replace(config.settings, **{**base, **kw})
        for mod in (auth, registration, registration_routes, public, roster_history):
            monkeypatch.setattr(mod, "settings", s)
    apply()
    return apply


@pytest.fixture(autouse=True)
def fresh_cache():
    roster_history.reset_cache()
    yield
    roster_history.reset_cache()


class League:
    """Stands in for httpx.get: answers from `known`, or raises/returns `fault`."""

    def __init__(self, monkeypatch):
        self.calls = []
        self.known = {}
        self.fault = None
        monkeypatch.setattr(roster_history.httpx, "get", self)

    def __call__(self, url, params=None, headers=None, timeout=None, follow_redirects=None):
        self.calls.append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        if isinstance(self.fault, Exception):
            raise self.fault
        req = httpx.Request("GET", url)
        if self.fault is not None:
            return httpx.Response(200 if isinstance(self.fault, dict) else self.fault,
                                  json=self.fault if isinstance(self.fault, dict) else {},
                                  request=req)
        players = []
        for _, sid in params:
            hist = self.known.get(sid)
            players.append({"steamId64": sid, "found": hist is not None, "history": hist or []})
        return httpx.Response(200, json={"players": players}, request=req)


@pytest.fixture
def league(monkeypatch):
    return League(monkeypatch)


def seat(sdb, edition, team, steam):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, %s)", (edition, team))
    tid = sdb.one("SELECT id FROM lan_teams WHERE edition=? AND name=?", edition, team)["id"]
    sdb.execute("INSERT INTO lan_players (edition, team_id, steam_id, display_name) "
                "VALUES (%s, %s, %s, %s)", (edition, tid, steam, "p"))


# ── past LANs, local ─────────────────────────────────────────────────────
def test_past_lan_teams_match_every_stored_spelling_of_one_account(sdb):
    seat(sdb, OLD, "Old Universe One", "STEAM_1:1:11111")
    seat(sdb, "philly-2025", "Bare Id64", ID64_A)
    out = roster_history.lan_history([ID64_A], NEW)
    assert out[ID64_A] == [{"edition": OLD, "team": "Old Universe One"},
                           {"edition": "philly-2025", "team": "Bare Id64"}]


def test_the_current_edition_is_not_history(sdb):
    seat(sdb, NEW, "This Year", STEAM_A)
    assert roster_history.lan_history([ID64_A], NEW)[ID64_A] == []


def test_a_flipped_y_digit_is_someone_else(sdb):
    seat(sdb, OLD, "Other Person", "STEAM_0:0:11111")
    assert roster_history.lan_history([ID64_A], NEW)[ID64_A] == []


# ── league, remote ───────────────────────────────────────────────────────
def test_league_history_is_asked_by_id64_with_the_secret_and_cached(cfg, league):
    league.known[ID64_A] = [{"season": 10, "team": "Bravo", "division": "Gold"}]
    first = roster_history.league_history([ID64_A, ID64_B])
    assert first[ID64_A] == {"found": True, "suspension": None, "profile_path": None, "history": [
        {"season": 10, "team": "Bravo", "division": "Gold"}]}
    assert first[ID64_B] == {"found": False, "history": [], "suspension": None, "profile_path": None}
    call = league.calls[0]
    assert call["params"] == [("steamId", ID64_A), ("steamId", ID64_B)]
    assert call["headers"] == {"x-internal-lan": "test-secret"}
    assert call["timeout"] <= 5
    roster_history.league_history([ID64_A, ID64_B])
    assert len(league.calls) == 1


@pytest.mark.parametrize("fault", [
    httpx.ReadTimeout("slow"), httpx.ConnectError("down"), 500, 401, 503,
    {"players": "nope"}, {"players": [{"steamId64": "x"}]}, {"players": []},
])
def test_any_league_failure_reads_as_unavailable_never_as_no_history(cfg, league, fault):
    league.fault = fault
    assert roster_history.league_history([ID64_A]) == {ID64_A: None}


def test_after_a_failure_the_league_is_skipped_rather_than_retried_per_view(cfg, league):
    league.fault = httpx.ReadTimeout("slow")
    roster_history.league_history([ID64_A])
    roster_history.league_history([ID64_A])
    assert len(league.calls) == 1


def test_unconfigured_league_is_unavailable_and_never_called(cfg, league):
    cfg(league_history_secret="")
    assert roster_history.league_history([ID64_A]) == {ID64_A: None}
    cfg(league_history_url="")
    assert roster_history.league_history([ID64_A]) == {ID64_A: None}
    assert league.calls == []


def test_for_roster_ignores_blank_and_unreadable_ids(sdb, cfg, league):
    out = roster_history.for_roster([None, "", "someplayer"], NEW)
    assert out == {"players": {}, "league_unavailable": False}
    assert league.calls == []


# ── through the captain page ─────────────────────────────────────────────
@pytest.fixture
def rdb(monkeypatch, sdb):
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(registration.db, fn, getattr(sdb, fn))
    return sdb


def test_the_captain_page_shows_past_lan_and_league_history(client, rdb, cfg, league):
    seat(rdb, OLD, "Last Year Team", STEAM_A)
    league.known[ID64_A] = [{"season": 9, "team": "Charlie", "division": "Silver"}]
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    page = client.get("/register").text
    assert f"{OLD} Last Year Team" in page
    assert "S9 Charlie Silver" in page
    assert "unavailable" not in page


def test_an_unknown_player_shows_no_history_rather_than_someone_elses(client, rdb, cfg, league):
    seat(rdb, OLD, "Someone Else", "STEAM_0:0:11111")
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    page = client.get("/register").text
    assert "no earlier LAN team" in page and "no league record" in page
    assert "Someone Else" not in page


def test_an_invite_with_a_steam_hint_shows_that_players_history(client, rdb, cfg, league):
    league.known[ID64_B] = [{"season": 8, "team": "Delta", "division": None}]
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    assert post(client, "/register/invite", label="rifle", steam_hint=STEAM_B).status_code == 303
    assert "S8 Delta" in client.get("/register").text


def test_registration_still_works_when_the_league_times_out(client, rdb, cfg, league):
    league.fault = httpx.ReadTimeout("slow")
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    page = client.get("/register")
    assert page.status_code == 200
    assert "League history is unavailable right now" in page.text
    assert post(client, "/register/invite", label="rifle", steam_hint=STEAM_B).status_code == 303
    assert rdb.count("lan_invites") == 1
