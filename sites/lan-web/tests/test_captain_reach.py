"""The staff check for captains the DM bot cannot reach: a banner while the bot
token is unset, the unreachable captains listed when it is set, and a Discord
failure degrading to "unknown" instead of breaking the page."""
import urllib.error
from dataclasses import replace

import pytest

from app import captain_reach, config, db, notify
from conftest import sign_in

STAFF = 218890328273321984
IN_GUILD = "155592212300824576"
OUTSIDE = "91799469086998528"
GUILD = "111111111111111111"

CAPTAINS = [
    {"display_name": "Able", "discord_id": int(IN_GUILD), "team": "Alpha"},
    {"display_name": "Baker", "discord_id": int(OUTSIDE), "team": "Bravo"},
    {"display_name": "Charlie", "discord_id": None, "team": "Charlie"},
]


class Roster:
    def query_all(self, sql, params=None):
        if "FROM lan_admins" in sql:
            return [{"discord_id": STAFF, "label": "staff"}]
        if "is_captain = 1" in sql:
            return [dict(c) for c in CAPTAINS]
        return []

    def query_one(self, sql, params=None):
        return None


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    r = Roster()
    monkeypatch.setattr(db, "query_all", r.query_all)
    monkeypatch.setattr(db, "query_one", r.query_one)

    def no_dm(*a, **k):
        raise AssertionError("the reach check must never open or send a DM")
    monkeypatch.setattr(notify, "_post", no_dm)
    captain_reach.clear_cache()
    yield
    captain_reach.clear_cache()


def _token(monkeypatch, value):
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_bot_token=value))


def _discord(monkeypatch, members_fail=False):
    calls = []

    def fake_get(path, token):
        calls.append(path)
        if path == "/users/@me/guilds":
            return [{"id": GUILD}]
        if members_fail:
            raise urllib.error.URLError("down")
        if path == f"/guilds/{GUILD}/members/{IN_GUILD}":
            return {"user": {"id": IN_GUILD}}
        return None
    monkeypatch.setattr(captain_reach, "_get", fake_get)
    return calls


def test_token_unset_shows_the_banner_and_checks_nothing(client, monkeypatch):
    _token(monkeypatch, "")
    calls = _discord(monkeypatch)
    sign_in(client, STAFF)
    for path in ("/admin", "/admin/captain-dms"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert "data-dm-off" in r.text and "DMs are <strong>off</strong>" in r.text
    assert calls == []


def test_the_banner_points_staff_at_captain_dms_not_at_a_variable(client, monkeypatch):
    _token(monkeypatch, "")
    _discord(monkeypatch)
    sign_in(client, STAFF)
    banner = client.get("/admin").text.split("data-dm-off", 1)[1].split("</div>", 1)[0]
    assert "LAN_DISCORD_BOT_TOKEN" not in banner and "style=" not in banner
    assert '/admin/captain-dms">Captain DMs</a>' in banner
    page = client.get("/admin/captain-dms").text
    assert "<code>LAN_DISCORD_BOT_TOKEN</code>" in page  # control: the page that explains it still names it


def test_token_set_lists_the_unreachable_captain(client, monkeypatch):
    _token(monkeypatch, "x")
    calls = _discord(monkeypatch)
    sign_in(client, STAFF)
    r = client.get("/admin/captain-dms")
    assert r.status_code == 200
    assert "data-dm-off" not in r.text
    assert 'data-reach="unreachable"' in r.text and "Baker" in r.text
    assert 'data-reach="no_id"' in r.text and "Charlie" in r.text
    assert "Able" not in r.text and "The bot can reach 1 of 3 captains" in r.text  # control: the reachable one is counted, not listed
    assert calls                                                     # control: Discord was actually asked


def test_a_discord_error_reads_unknown_and_the_page_renders(client, monkeypatch):
    _token(monkeypatch, "x")
    _discord(monkeypatch, members_fail=True)
    sign_in(client, STAFF)
    r = client.get("/admin/captain-dms")
    assert r.status_code == 200
    assert 'data-reach="unknown"' in r.text
    assert 'data-reach="unreachable"' not in r.text


def test_a_guild_list_failure_reads_unknown(client, monkeypatch):
    _token(monkeypatch, "x")

    def boom(path, token):
        raise urllib.error.HTTPError(path, 500, "err", {}, None)
    monkeypatch.setattr(captain_reach, "_get", boom)
    sign_in(client, STAFF)
    r = client.get("/admin/captain-dms")
    assert r.status_code == 200 and r.text.count('data-reach="unknown"') == 2


def test_refresh_is_cached_and_throttled(client, monkeypatch):
    _token(monkeypatch, "x")
    calls = _discord(monkeypatch)
    captain_reach.report(now=1000.0)
    n = len(calls)
    assert n > 0
    captain_reach.report(force=True, now=1000.0 + captain_reach.MIN_REFRESH - 1)
    captain_reach.report(now=1000.0 + captain_reach.TTL - 1)
    assert len(calls) == n
    captain_reach.report(force=True, now=1000.0 + captain_reach.MIN_REFRESH)
    assert len(calls) == 2 * n                                       # control: a refresh past the floor does ask


def test_a_rate_limit_stops_the_run_and_backs_off(monkeypatch):
    _token(monkeypatch, "x")
    calls = []

    def limited(path, token):
        calls.append(path)
        if path == "/users/@me/guilds":
            return [{"id": GUILD}]
        raise captain_reach.RateLimited(300)
    monkeypatch.setattr(captain_reach, "_get", limited)
    rep = captain_reach.report(now=1000.0)
    assert [r["status"] for r in rep["rows"]] == ["unknown", "unknown", "no_id"]
    assert len(calls) == 2                                           # stopped at the first 429
    captain_reach.report(force=True, now=1000.0 + captain_reach.MIN_REFRESH)
    assert len(calls) == 2                                           # still inside retry_after


def test_refresh_route_redirects_back(client, monkeypatch):
    _token(monkeypatch, "x")
    _discord(monkeypatch)
    sign_in(client, STAFF)
    r = client.post("/admin/captain-dms/refresh", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/admin/captain-dms")


def test_a_refused_dm_is_listed_against_its_captain(client, monkeypatch):
    _token(monkeypatch, "x")
    _discord(monkeypatch)
    real = db.query_all

    def with_failure(sql, params=None):
        if "FROM lan_dm_failures" in sql:
            return [{"discord_id": int(IN_GUILD), "code": 50007, "detail": "Cannot send",
                     "failed_at": "2027-07-31 14:00:00"}]
        return real(sql, params)
    monkeypatch.setattr(db, "query_all", with_failure)
    sign_in(client, STAFF)
    r = client.get("/admin/captain-dms")
    assert r.status_code == 200
    assert f'data-dm-failed="{IN_GUILD}"' in r.text and "DMs are closed to the bot" in r.text
    assert "Able (Alpha)" in r.text
