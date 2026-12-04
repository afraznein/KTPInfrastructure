"""A public LAN roster links a player's name to their ktpleague.gg profile, but
only where the league knows the SteamID and that SteamID was proven by a Steam
sign-in. No path from the league, an odd one, or a league that is down all mean
no link, and the page still renders."""
from dataclasses import replace

import httpx
import pytest

from app import auth, config, db, registration, roster_history
from app.routes import public, registration_routes
from test_roster_history import ID64_A, ID64_B, URL
from test_team_registration import ADMIN, NEW, STEAM_A, STEAM_B, SqliteDB, sign_in

ORIGIN = "https://league.invalid"


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    s.conn.executescript("CREATE TABLE IF NOT EXISTS lan_settings (k TEXT PRIMARY KEY, v TEXT);")
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    def apply(**kw):
        base = dict(edition=NEW, registration_enabled=True, registration_closes="",
                    roster_max=10, team_cap=None, entry_fee="", admin_discord_ids=frozenset({ADMIN}),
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
    """Stands in for httpx.get; `paths` maps a SteamID64 to the profilePath to
    send. An id absent from it gets no such key, as an unknown player does."""

    def __init__(self, monkeypatch):
        self.paths, self.fault, self.calls = {}, None, 0
        monkeypatch.setattr(roster_history.httpx, "get", self)

    def __call__(self, url, params=None, headers=None, timeout=None, follow_redirects=None):
        self.calls += 1
        if self.fault is not None:
            raise self.fault
        players = []
        for _, sid in params:
            p = {"steamId64": sid, "found": sid in self.paths, "history": []}
            if sid in self.paths:
                p["profilePath"] = self.paths[sid]
            players.append(p)
        return httpx.Response(200, json={"players": players}, request=httpx.Request("GET", url))


@pytest.fixture
def league(monkeypatch):
    return League(monkeypatch)


@pytest.fixture
def roster(sdb, cfg):
    """An approved team: `ace` proved his SteamID, `typed` did not."""
    sdb.execute("INSERT INTO lan_teams (edition, name, tag) VALUES (%s,%s,%s)", (NEW, "Alpha", "ALP"))
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    for name, steam, proven in (("ace", STEAM_A, "2027-01-01 00:00:00"), ("typed", STEAM_B, None)):
        sdb.execute("INSERT INTO lan_players (edition, team_id, display_name, steam_id, steam_verified_at) "
                    "VALUES (%s,%s,%s,%s,%s)", (NEW, tid, name, steam, proven))
    return tid


def urls(tid):
    return roster_history.profile_urls([tid], NEW)


# ── which players get a link ─────────────────────────────────────────────
def test_a_proven_player_the_league_knows_gets_their_profile_url(roster, league):
    league.paths[ID64_A] = "/player/ace.of.spades"
    assert urls(roster) == {(roster, "ace"): ORIGIN + "/player/ace.of.spades"}


def test_a_typed_steamid_gets_no_link_even_when_the_league_knows_it(roster, league):
    league.paths = {ID64_A: "/player/ace", ID64_B: "/player/typed"}
    assert (roster, "typed") not in urls(roster)
    assert (roster, "ace") in urls(roster)


def test_a_typed_steamid_is_never_even_asked_about(roster, league, monkeypatch):
    asked = []
    monkeypatch.setattr(roster_history, "league_history",
                        lambda ids: asked.extend(ids) or {})
    urls(roster)
    assert asked == [ID64_A]


def test_a_player_the_league_does_not_know_gets_no_link(roster, league):
    assert urls(roster) == {}


@pytest.mark.parametrize("path", [
    "https://evil.invalid/player/ace", "//evil.invalid/player/ace", "/player/", "/player/a/b",
    "/player/ace?x=1", "/player/ace#frag", "/registry/7", "/player/ace\nx", "player/ace",
    '/player/"><script>', 7, None, ["/player/ace"], "/player/" + "a" * 129,
])
def test_only_a_plain_player_path_becomes_a_link(roster, league, path):
    league.paths[ID64_A] = path
    assert urls(roster) == {}


def test_a_league_outage_means_no_links_not_an_error(roster, league):
    league.fault = httpx.ReadTimeout("slow")
    assert urls(roster) == {}


def test_a_database_error_means_no_links_not_an_error(roster, league, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db, "query_all", down)
    assert urls(roster) == {}


def test_an_unconfigured_league_is_never_called(roster, league, cfg):
    cfg(league_history_secret="")
    assert urls(roster) == {} and league.calls == 0
    cfg(league_history_url="")
    assert urls(roster) == {} and league.calls == 0


def test_a_plain_http_league_url_gives_no_links(roster, league, cfg):
    cfg(league_history_url="http://league.invalid/api/internal/lan/player-history")
    league.paths[ID64_A] = "/player/ace"
    assert urls(roster) == {}


def test_another_editions_roster_row_gets_no_link(roster, league, sdb):
    league.paths[ID64_A] = "/player/ace"
    assert roster_history.profile_urls([roster], "some-other-year") == {}


# ── the pages ────────────────────────────────────────────────────────────
LINK = f'<a href="{ORIGIN}/player/ace" rel="noopener"'


def test_the_team_page_links_the_proven_player_and_not_the_typed_one(client, roster, league):
    league.paths = {ID64_A: "/player/ace", ID64_B: "/player/typed"}
    page = client.get(f"/team/{roster}").text
    assert LINK in page and "/player/typed" not in page
    assert ">typed<" in page                      # still on the roster, as plain text


def test_the_registered_teams_list_links_the_same_way(client, roster, league):
    league.paths = {ID64_A: "/player/ace", ID64_B: "/player/typed"}
    page = client.get("/registration").text
    assert LINK in page and "/player/typed" not in page


def test_the_pages_render_plain_names_when_the_league_is_down(client, roster, league):
    league.fault = httpx.ConnectError("down")
    for path in (f"/team/{roster}", "/registration"):
        r = client.get(path)
        assert r.status_code == 200 and "ace" in r.text and "league.invalid" not in r.text


def test_a_pending_teams_page_asks_the_league_nothing(client, roster, league, sdb):
    sdb.execute("UPDATE lan_teams SET registered_by=%s", (ADMIN,))
    league.paths[ID64_A] = "/player/ace"
    sign_in(client, ADMIN, "staff")
    page = client.get(f"/team/{roster}")
    assert page.status_code == 200 and "league.invalid" not in page.text and league.calls == 0


def test_no_steamid_reaches_either_public_page(client, roster, league):
    league.paths[ID64_A] = "/player/ace"
    for path in (f"/team/{roster}", "/registration"):
        page = client.get(path).text
        assert STEAM_A not in page and ID64_A not in page
