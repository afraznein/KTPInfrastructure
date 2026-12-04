"""A live league suspension reaches LAN staff as a flag on the approval and
placement screens. It blocks nothing, a player never sees it, and a league
that did not answer the question reads as unknown, never as clear."""
import re
from dataclasses import replace

import httpx
import pytest

from app import auth, config, db, free_agents, registration, roster_history
from app.routes import free_agent_routes, public, registration_routes
from test_free_agents import FA_SCHEMA, list_me
from test_roster_history import ID64_A, ID64_B, URL
from test_team_registration import (ADMIN, CAPTAIN, NEW, PLAYER, STEAM_A, STEAM_B, SqliteDB, post,
                                    register, sign_in)

UNSET = object()
CURRENT = {"active": True, "record": "current", "endsAt": None}
DATED = {"active": True, "record": "current", "endsAt": "2027-03-01T05:00:00.000Z"}
HISTORICAL = {"active": True, "record": "historical", "endsAt": "2027-08-15"}
CLEAR = {"active": False}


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


class League:
    """Stands in for httpx.get. `flags` maps a SteamID64 to the leagueSuspension
    value to send; an id absent from it gets no such field, as an old build sends."""

    def __init__(self, monkeypatch):
        self.flags = {}
        self.fault = None
        self.extra = {}
        monkeypatch.setattr(roster_history.httpx, "get", self)

    def __call__(self, url, params=None, headers=None, timeout=None, follow_redirects=None):
        if self.fault is not None:
            raise self.fault
        players = []
        for _, sid in params:
            p = {"steamId64": sid, "found": True, "history": [], **self.extra}
            if sid in self.flags:
                p["leagueSuspension"] = self.flags[sid]
            players.append(p)
        return httpx.Response(200, json={"players": players}, request=httpx.Request("GET", url))


@pytest.fixture
def league(monkeypatch):
    return League(monkeypatch)


def flag_of(id64=ID64_A):
    return roster_history.league_history([id64])[id64]["suspension"]


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ── reading the field ────────────────────────────────────────────────────
def test_an_explicit_no_is_the_only_thing_that_reads_as_not_suspended(cfg, league):
    league.flags[ID64_A] = CLEAR
    assert flag_of() == {"active": False}
    assert roster_history.suspended(roster_history.league_history([ID64_A])[ID64_A]) is False


def test_a_current_suspension_is_a_flag_with_no_end_date(cfg, league):
    league.flags[ID64_A] = CURRENT
    assert flag_of() == {"active": True, "record": "current", "ends_on": None}


def test_a_dated_suspension_keeps_the_date_only(cfg, league):
    league.flags[ID64_A] = DATED
    assert flag_of() == {"active": True, "record": "current", "ends_on": "2027-03-01"}


def test_a_historical_record_is_kept_as_historical(cfg, league):
    league.flags[ID64_A] = HISTORICAL
    assert flag_of() == {"active": True, "record": "historical", "ends_on": "2027-08-15"}


def test_an_old_league_build_without_the_field_is_unknown(cfg, league):
    got = roster_history.league_history([ID64_A])[ID64_A]
    assert got["suspension"] is None and got["found"] is True
    assert roster_history.suspended(got) is False


@pytest.mark.parametrize("raw", [
    None, "no", 0, [], {}, {"active": "false"}, {"active": 0}, {"active": None},
    {"active": True}, {"active": True, "record": "other", "endsAt": None},
    {"active": True, "record": "current", "endsAt": 20270301},
    {"active": True, "record": "current", "endsAt": "soon"},
])
def test_any_shape_we_did_not_ask_for_is_unknown_never_clear(cfg, league, raw):
    league.flags[ID64_A] = raw
    got = roster_history.league_history([ID64_A])[ID64_A]
    assert got["suspension"] is None
    assert got["history"] == []            # the history half is still used


def test_a_league_error_is_unknown(cfg, league):
    league.fault = httpx.ReadTimeout("slow")
    assert roster_history.league_history([ID64_A])[ID64_A] is None
    assert roster_history.suspended(None) is False


def test_no_reason_or_other_text_is_kept(cfg, league):
    league.flags[ID64_A] = {**CURRENT, "reason": "SECRET-REASON", "handle": "SECRET-HANDLE"}
    assert "SECRET" not in repr(roster_history.league_history([ID64_A]))


# ── the staff approval screen ────────────────────────────────────────────
@pytest.fixture
def pending(client, sdb, cfg, league):
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    return sdb


def staff_page(client):
    sign_in(client, ADMIN, "staff")
    r = client.get("/admin/registration")
    assert r.status_code == 200
    return text(r.text)


def test_staff_see_a_current_suspension_on_the_approval_screen(client, pending, league):
    league.flags[ID64_A] = CURRENT
    page = staff_page(client)
    assert "SUSPENDED IN THE LEAGUE · current · no end date" in page
    assert "1 player on these rosters is suspended in the league" in page


def test_staff_see_the_end_date_when_there_is_one(client, pending, league):
    league.flags[ID64_A] = DATED
    assert "SUSPENDED IN THE LEAGUE · current · ends 2027-03-01" in staff_page(client)


def test_a_historical_record_is_labelled_as_one(client, pending, league):
    league.flags[ID64_A] = HISTORICAL
    page = staff_page(client)
    assert "SUSPENDED IN THE LEAGUE · historical record (from before the league site) · ends 2027-08-15" in page
    assert "· current ·" not in page


def test_a_clear_player_reads_none_in_effect(client, pending, league):
    league.flags[ID64_A] = CLEAR
    page = staff_page(client)
    assert "League suspension none in effect" in page
    assert "SUSPENDED IN THE LEAGUE" not in page and "suspended in the league." not in page


def test_an_old_league_build_shows_unknown_not_clear(client, pending, league):
    page = staff_page(client)
    assert "League suspension unknown" in page
    assert "none in effect" not in page and "SUSPENDED IN THE LEAGUE" not in page


def test_a_league_outage_shows_unknown_and_says_so(client, pending, league):
    league.fault = httpx.ConnectError("down")
    page = staff_page(client)
    assert "League suspension unknown (league unavailable)" in page
    assert "none in effect" not in page
    assert "could not be read for at least one player" in page


def test_the_approval_screen_now_carries_the_history_line(client, pending, league):
    league.extra = {"history": [{"season": 9, "team": "Charlie", "division": "Silver"}]}
    league.flags[ID64_A] = CLEAR
    assert "S9 Charlie Silver" in staff_page(client)


def test_a_reason_sent_by_the_league_never_reaches_the_page(client, pending, league):
    league.flags[ID64_A] = {**CURRENT, "reason": "SECRET-REASON"}
    sign_in(client, ADMIN, "staff")
    assert "SECRET-REASON" not in client.get("/admin/registration").text


def test_a_suspended_players_team_can_still_be_approved(client, pending, league):
    league.flags[ID64_A] = CURRENT
    tid = pending.one("SELECT id FROM lan_teams")["id"]
    sign_in(client, ADMIN, "staff")
    assert post(client, "/admin/registration/approve", team_id=str(tid), approve="1").status_code == 303
    assert pending.one("SELECT approved_at FROM lan_teams")["approved_at"]


def test_a_suspended_player_can_still_register(client, sdb, cfg, league):
    league.flags[ID64_A] = CURRENT
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    assert sdb.count("lan_teams") == 1


# ── never shown to the player ────────────────────────────────────────────
def test_the_captain_page_never_shows_the_flag(client, pending, league):
    league.flags[ID64_A] = CURRENT
    page = client.get("/register").text
    assert "no roster history" in page       # control: the history line rendered
    assert "uspen" not in page


def test_the_free_agent_page_and_public_list_never_show_the_flag(client, sdb, cfg, league):
    league.flags[ID64_B] = CURRENT
    sign_in(client, PLAYER, "discordname")
    assert list_me(client, steam=STEAM_B).status_code == 303
    mine = client.get("/free-agents/me").text
    assert "Your roster history" in mine and "uspen" not in mine
    assert "uspen" not in client.get("/free-agents").text


def test_staff_placing_a_free_agent_see_the_flag(client, sdb, cfg, league):
    league.flags[ID64_B] = HISTORICAL
    sign_in(client, PLAYER, "discordname")
    assert list_me(client, steam=STEAM_B).status_code == 303
    sign_in(client, ADMIN, "staff")
    page = text(client.get("/admin/free-agents").text)
    assert "SUSPENDED IN THE LEAGUE · historical record" in page
