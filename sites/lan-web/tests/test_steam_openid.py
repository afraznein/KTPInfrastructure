"""A SteamID on a self-service roster row is one Steam vouched for: the OpenID
assertion is pinned to the flow that asked, confirmed with Steam, and single-use.
SteamIDs here are synthetic."""
import datetime
import time
from urllib.parse import parse_qsl, urlsplit

import pytest

from app import free_agents, identity, registration, roster_history, steam_openid
from app.routes import registration_routes, steam_routes
from conftest import _mint, prove_steam, session_of
from test_free_agents import FA_SCHEMA
from test_team_registration import (ADMIN, CAPTAIN, OTHER, PLAYER, STEAM_A, STEAM_B, STEAM_C,
                                    accept, cfg, make_invite, post, register, sdb,  # noqa: F401
                                    sign_in)

ID64_A = registration.normalize_steam_id(STEAM_A).steam_id64
RETURN_TO = "http://testserver/steam/callback?n=abc"
NOW = datetime.datetime(2027, 3, 1, 12, 0, 0, tzinfo=datetime.timezone.utc).timestamp()
NONCES = ("CREATE TABLE lan_steam_openid_nonces "
          "(nonce TEXT PRIMARY KEY, forget_after TEXT NOT NULL);")


def nonce_at(ts, tail="xYz1"):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ") + tail


def assertion(return_to=RETURN_TO, id64=ID64_A, nonce=None, **over):
    claimed = f"https://steamcommunity.com/openid/id/{id64}"
    fields = {
        "openid.ns": steam_openid.NS, "openid.mode": "id_res",
        "openid.op_endpoint": steam_openid.ENDPOINT,
        "openid.claimed_id": claimed, "openid.identity": claimed,
        "openid.return_to": return_to,
        "openid.response_nonce": nonce or nonce_at(NOW),
        "openid.assoc_handle": "1234567890",
        "openid.signed": "signed,op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle",
        "openid.sig": "c2lnbmF0dXJl",
    }
    fields.update({f"openid.{k}": v for k, v in over.items()})
    return list(fields.items())


class Steam:
    """Stands in for Steam's check_authentication and for the nonce store."""

    def __init__(self, says=True):
        self.says, self.asked, self.spent = says, [], []

    def ask(self, fields):
        self.asked.append(dict(fields))
        return self.says

    def consume(self, nonce, forget_after, now):
        if nonce in self.spent:
            return "replayed"
        self.spent.append(nonce)
        return "first_use"

    def verify(self, pairs, return_to=RETURN_TO):
        return steam_openid.verify(pairs, return_to, now=NOW, ask=self.ask, consume=self.consume)


# ── the assertion ────────────────────────────────────────────────────────
def test_a_sound_assertion_yields_the_steamid64_and_its_legacy_form():
    s = Steam()
    r = s.verify(assertion())
    assert r == steam_openid.Result(True, ID64_A)
    assert registration.normalize_steam_id(r.steam_id64).legacy == STEAM_A
    assert len(s.asked) == 1 and len(s.spent) == 1


def test_an_assertion_steam_does_not_confirm_is_refused_and_burns_no_nonce():
    s = Steam(says=False)
    assert s.verify(assertion()).reason == "check_authentication"
    assert s.spent == []


def test_steam_being_unreachable_refuses():
    def down(_fields):
        raise OSError("no route")
    r = steam_openid.verify(assertion(), RETURN_TO, now=NOW, ask=down, consume=Steam().consume)
    assert r.reason == "check_authentication"


def test_a_replayed_assertion_is_refused():
    s = Steam()
    assert s.verify(assertion()).valid
    assert s.verify(assertion()).reason == "nonce_replayed"


def test_a_repeated_openid_parameter_is_refused_before_steam_is_asked():
    s = Steam()
    other = "https://steamcommunity.com/openid/id/76561197960265729"
    for dup in [("openid.claimed_id", other), ("openid.identity", other),
                ("openid.return_to", RETURN_TO), ("openid.sig", "x"), ("openid.mode", "id_res")]:
        for pairs in (assertion() + [dup], [dup] + assertion()):
            assert s.verify(pairs).reason == "duplicate_param", dup
    assert s.asked == [] and s.spent == []


def test_a_repeated_parameter_outside_openid_is_not_this_checks_business():
    assert Steam().verify(assertion() + [("utm", "1"), ("utm", "2")]).valid


@pytest.mark.parametrize("over,reason", [
    ({"return_to": "http://testserver/steam/callback?n=other"}, "return_to"),
    ({"return_to": "https://evil.example/steam/callback?n=abc"}, "return_to"),
    ({"mode": "cancel"}, "mode"),
    ({"ns": "http://example.com/ns"}, "ns"),
    ({"op_endpoint": "https://steamcommunity.com.evil.example/openid/login"}, "op_endpoint"),
    ({"identity": "https://steamcommunity.com/openid/id/76561197960265729"}, "identity"),
    ({"claimed_id": "https://evil.example/openid/id/" + ID64_A,
      "identity": "https://evil.example/openid/id/" + ID64_A}, "identity"),
    ({"claimed_id": "http://steamcommunity.com/openid/id/" + ID64_A,
      "identity": "http://steamcommunity.com/openid/id/" + ID64_A}, "identity"),
    ({"claimed_id": "https://steamcommunity.com/openid/id/12345678901234567",
      "identity": "https://steamcommunity.com/openid/id/12345678901234567"}, "identity"),
    ({"signed": "signed,op_endpoint,identity,return_to,response_nonce,assoc_handle"}, "unsigned_field"),
    ({"signed": "signed,op_endpoint,claimed_id,identity,response_nonce,assoc_handle"}, "unsigned_field"),
    ({"response_nonce": nonce_at(NOW - steam_openid.NONCE_MAX_AGE - 1)}, "response_nonce"),
    ({"response_nonce": nonce_at(NOW + steam_openid.NONCE_MAX_SKEW + 1)}, "response_nonce"),
    ({"response_nonce": "not-a-nonce"}, "response_nonce"),
    ({"response_nonce": nonce_at(NOW, "x" * 300)}, "response_nonce"),
])
def test_an_assertion_for_another_flow_site_or_time_is_refused(over, reason):
    s = Steam()
    assert s.verify(assertion(**over)).reason == reason
    assert s.asked == [] and s.spent == []


def test_a_missing_field_is_refused():
    for gone in ("openid.assoc_handle", "openid.response_nonce", "openid.claimed_id"):
        pairs = [(k, v) for k, v in assertion() if k != gone]
        assert not Steam().verify(pairs).valid, gone


def test_an_empty_expected_return_to_never_matches():
    assert Steam().verify(assertion(return_to=""), return_to="").reason == "return_to"


def test_the_nonce_edges_are_accepted():
    for ts in (NOW - steam_openid.NONCE_MAX_AGE, NOW + steam_openid.NONCE_MAX_SKEW):
        assert Steam().verify(assertion(nonce=nonce_at(ts))).valid


def test_check_authentication_sends_back_exactly_what_was_checked(monkeypatch):
    sent = {}

    class R:
        status_code, text = 200, "ns:http://specs.openid.net/auth/2.0\nis_valid:true\n"

    def fake_post(url, data, timeout, follow_redirects):
        sent.update(url=url, data=data, follow=follow_redirects)
        return R()

    monkeypatch.setattr(steam_openid.httpx, "post", fake_post)
    fields = dict(assertion())
    assert steam_openid.ask_steam(fields) is True
    assert sent["url"] == steam_openid.ENDPOINT and sent["follow"] is False
    assert sent["data"] == {**fields, "openid.mode": "check_authentication"}


@pytest.mark.parametrize("status,text", [
    (200, "ns:http://specs.openid.net/auth/2.0\nis_valid:false\n"),
    (200, "is_valid:trueish\n"),
    (200, "<html>is_valid:true</html>"),
    (500, "is_valid:true\n"),
])
def test_only_a_plain_is_valid_true_line_on_a_200_counts(monkeypatch, status, text):
    R = type("R", (), {"status_code": status, "text": text})
    monkeypatch.setattr(steam_openid.httpx, "post", lambda *a, **k: R())
    assert steam_openid.ask_steam(dict(assertion())) is False


# ── the nonce store ──────────────────────────────────────────────────────
@pytest.fixture
def store(sdb):
    sdb.conn.executescript(NONCES + FA_SCHEMA)
    return sdb


def test_the_store_takes_a_nonce_once(store):
    n = nonce_at(NOW)
    assert steam_openid.consume_nonce(n, NOW + 360, NOW) == "first_use"
    assert steam_openid.consume_nonce(n, NOW + 360, NOW) == "replayed"
    assert steam_openid.consume_nonce(nonce_at(NOW, "other"), NOW + 360, NOW) == "first_use"


def test_the_store_forgets_a_nonce_only_after_its_window(store):
    n = nonce_at(NOW)
    steam_openid.consume_nonce(n, NOW + 360, NOW)
    steam_openid.consume_nonce(nonce_at(NOW + 300, "b"), NOW + 660, NOW + 300)
    assert store.count("lan_steam_openid_nonces") == 2
    steam_openid.consume_nonce(nonce_at(NOW + 400, "c"), NOW + 760, NOW + 400)
    assert store.count("lan_steam_openid_nonces") == 2      # the first one is gone


def test_a_missing_store_refuses_rather_than_waving_the_assertion_through(sdb):
    r = steam_openid.verify(assertion(), RETURN_TO, now=NOW, ask=lambda _f: True)
    assert r.reason == "nonce_store"


# ── the routes ───────────────────────────────────────────────────────────
@pytest.fixture
def steam(store, cfg, monkeypatch):
    """Steam confirms whatever it is asked, unless a test says otherwise."""
    s = Steam()
    monkeypatch.setattr(steam_openid, "ask_steam", s.ask)
    s.spread = lambda: [monkeypatch.setattr(m, "settings", registration_routes.settings)
                        for m in (steam_routes, identity, roster_history, free_agents)]
    s.spread()
    return s


def start(client, nxt="/register"):
    r = client.get("/steam/start", params={"next": nxt}, follow_redirects=False)
    assert r.status_code == 303
    q = dict(parse_qsl(urlsplit(r.headers["location"]).query))
    return r, q


def callback(client, pairs):
    return client.get("/steam/callback", params=pairs, follow_redirects=False)


def come_back(client, id64=ID64_A, nxt="/register", **over):
    """A whole sign-in as Steam would complete it."""
    _, q = start(client, nxt)
    n = dict(parse_qsl(urlsplit(q["openid.return_to"]).query))["n"]
    return callback(client, [("n", n)] + assertion(
        return_to=q["openid.return_to"], id64=id64, nonce=nonce_at(time.time()), **over))


def forget_steam(client):
    s = session_of(client)
    s.pop(steam_openid.PROOF)
    client.cookies.clear()
    _mint(client, s)


def test_start_needs_a_discord_sign_in(client, steam):
    r = client.get("/steam/start", follow_redirects=False)
    assert r.status_code == 303 and "/login" in r.headers["location"]


def test_start_sends_the_browser_to_steam_for_this_site_only(client, steam):
    sign_in(client, CAPTAIN, "cap")
    r, q = start(client)
    assert r.headers["location"].startswith(steam_openid.ENDPOINT + "?")
    assert q["openid.mode"] == "checkid_setup" and q["openid.realm"] == "http://testserver"
    assert q["openid.return_to"].startswith("http://testserver/steam/callback?n=")
    assert q["openid.identity"] == q["openid.claimed_id"] == steam_openid.NS + "/identifier_select"


def test_a_verified_sign_in_registers_the_steamid_steam_named(client, steam, sdb):
    sign_in(client, CAPTAIN, "cap")
    assert "Sign in through Steam" in client.get("/register").text
    r = come_back(client)
    assert r.status_code == 303 and r.headers["location"] == "/register"
    page = client.get("/register").text
    assert STEAM_A in page and "confirmed by Steam sign-in" in page and 'name="steam_id"' not in page
    # whatever is typed is ignored: the row carries the proven id
    r = post(client, "/register", name="Alpha", tag="ALP", display_name="cap",
             steam_id=STEAM_C, accept_rules="1")
    assert r.status_code == 303
    p = sdb.one("SELECT steam_id, steam_verified_at FROM lan_players")
    assert p["steam_id"] == STEAM_A and p["steam_verified_at"]
    assert steam_openid.PROOF not in session_of(client)


def test_an_invited_player_joins_on_the_steamid_steam_named(client, steam, sdb):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert "Sign in through Steam" in client.get(f"/invite/{token}").text
    r = accept(client, token, steam=None, steam_id=STEAM_B)
    assert r.status_code == 400 and sdb.count("lan_players") == 1
    id64_b = registration.normalize_steam_id(STEAM_B).steam_id64
    r = come_back(client, id64=id64_b, nxt=f"/invite/{token}")
    assert r.headers["location"] == f"/invite/{token}"
    assert accept(client, token, steam=None, steam_id=STEAM_C).status_code == 303
    p = sdb.one("SELECT steam_id, steam_verified_at FROM lan_players WHERE is_captain=0")
    assert p["steam_id"] == STEAM_B and p["steam_verified_at"]


def _refused(client, r):
    assert r.status_code == 303 and "steam_error=1" in r.headers["location"]
    assert steam_openid.PROOF not in session_of(client)
    assert "Steam sign-in was not confirmed" in client.get(r.headers["location"]).text


def test_a_forged_assertion_leaves_no_proof(client, steam):
    steam.says = False
    sign_in(client, CAPTAIN, "cap")
    _refused(client, come_back(client))


def test_the_same_callback_cannot_be_presented_twice(client, steam):
    sign_in(client, CAPTAIN, "cap")
    _, q = start(client)
    n = dict(parse_qsl(urlsplit(q["openid.return_to"]).query))["n"]
    pairs = [("n", n)] + assertion(return_to=q["openid.return_to"], nonce=nonce_at(time.time()))
    assert "steam_error" not in callback(client, pairs).headers["location"]
    forget_steam(client)
    _refused(client, callback(client, pairs))


def test_a_spent_nonce_is_refused_in_a_fresh_flow(client, steam):
    """The session state alone would let this through; the store is what stops it."""
    sign_in(client, CAPTAIN, "cap")
    nonce = nonce_at(time.time())
    assert "steam_error" not in come_back(client, response_nonce=nonce).headers["location"]
    forget_steam(client)
    _refused(client, come_back(client, response_nonce=nonce))


def test_an_assertion_cannot_be_carried_to_another_account(client, steam):
    sign_in(client, CAPTAIN, "cap")
    _, q = start(client)
    n = dict(parse_qsl(urlsplit(q["openid.return_to"]).query))["n"]
    pairs = [("n", n)] + assertion(return_to=q["openid.return_to"], nonce=nonce_at(time.time()))
    sign_in(client, OTHER, "other")
    _, q2 = start(client)
    _refused(client, callback(client, pairs))
    assert steam.asked == []


def test_a_callback_with_no_flow_or_the_wrong_state_is_refused(client, steam):
    sign_in(client, CAPTAIN, "cap")
    _refused(client, callback(client, [("n", "x")] + assertion()))
    _, q = start(client)
    _refused(client, callback(client, [("n", "wrong")] + assertion(return_to=q["openid.return_to"])))
    assert steam.asked == []


def test_a_repeated_parameter_on_the_callback_is_refused(client, steam):
    sign_in(client, CAPTAIN, "cap")
    _, q = start(client)
    n = dict(parse_qsl(urlsplit(q["openid.return_to"]).query))["n"]
    good = assertion(return_to=q["openid.return_to"], nonce=nonce_at(time.time()))
    other = ("openid.claimed_id", "https://steamcommunity.com/openid/id/76561197960265729")
    _refused(client, callback(client, [("n", n)] + good + [other]))
    _, q = start(client)
    n = dict(parse_qsl(urlsplit(q["openid.return_to"]).query))["n"]
    good = assertion(return_to=q["openid.return_to"], nonce=nonce_at(time.time()))
    _refused(client, callback(client, [("n", n), ("n", n)] + good))
    assert steam.asked == []


def test_the_return_path_cannot_leave_the_site(client, steam):
    sign_in(client, CAPTAIN, "cap")
    r = come_back(client, nxt="https://evil.example/")
    assert r.headers["location"] == "/register"


# ── the proof ────────────────────────────────────────────────────────────
def test_a_stale_proof_registers_nothing(client, steam, sdb):
    sign_in(client, CAPTAIN, "cap")
    prove_steam(client, STEAM_A, age=steam_openid.PROOF_TTL + 5)
    r = register(client, steam=None)
    assert r.status_code == 400 and sdb.count("lan_teams") == 0


def test_a_proof_belongs_to_the_discord_account_that_made_it():
    class Req:
        session = {steam_openid.PROOF: {"id64": ID64_A, "did": CAPTAIN, "at": int(time.time())}}
    assert steam_openid.proven(Req, CAPTAIN).legacy == STEAM_A      # the control
    assert steam_openid.proven(Req, OTHER) is None
    assert steam_openid.proven(Req, None) is None


def test_a_malformed_proof_is_no_proof():
    for bad in [None, "x", {}, {"id64": "nope", "did": CAPTAIN, "at": int(time.time())},
                {"id64": ID64_A, "did": CAPTAIN, "at": "soon"},
                {"id64": ID64_A, "did": CAPTAIN, "at": int(time.time()) + 3600}]:
        Req = type("Req", (), {"session": {steam_openid.PROOF: bad}})
        assert steam_openid.proven(Req, CAPTAIN) is None, bad


def test_the_same_steam_account_cannot_take_two_seats(client, steam, sdb):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    sign_in(client, OTHER, "other")
    r = register(client, name="Beta", steam=STEAM_A)
    assert r.status_code == 400 and sdb.count("lan_teams") == 1


# ── staff: typed ids and the league cross-check ──────────────────────────
def test_a_staff_rebind_stops_the_row_claiming_steam_proved_it(client, steam, sdb):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    pid = sdb.one("SELECT id FROM lan_players")["id"]
    sign_in(client, ADMIN, "staff")
    r = post(client, "/admin/identity/rebind", player_id=str(pid), field="steam",
             value=STEAM_C, reason="wrong account at sign-up")
    assert r.status_code == 303
    p = sdb.one("SELECT steam_id, steam_verified_at FROM lan_players")
    assert p["steam_id"] == STEAM_C and p["steam_verified_at"] is None


def test_staff_see_rostered_steamids_the_league_does_not_know(client, steam, sdb, cfg, monkeypatch):
    cfg(league_history_url="https://league.example/h", league_history_secret="s")
    steam.spread()
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    for alias, sid in (("typo_tom", STEAM_B), ("known_kim", STEAM_C), ("nosteam_ned", "garbage")):
        sdb.execute("INSERT INTO lan_players (edition, team_id, display_name, steam_id) "
                    "VALUES (?,?,?,?)", ("denver-2027", tid, alias, sid))
    id64 = roster_history.id64_of
    answers = {id64(STEAM_A): {"found": False, "history": []},
               id64(STEAM_B): {"found": False, "history": []},
               id64(STEAM_C): {"found": True, "history": []}}
    monkeypatch.setattr(roster_history, "league_history", lambda ids: {i: answers[i] for i in ids})
    check = steam_routes.unknown_to_league()
    assert [p["display_name"] for p in check["unknown"]] == ["cap", "typo_tom"]
    assert [p["display_name"] for p in check["unreadable"]] == ["nosteam_ned"]
    assert check["unchecked"] == [] and check["total"] == 4

    sign_in(client, ADMIN, "staff")
    page = client.get("/admin/registration/steam-check").text
    assert "typo_tom" in page and "known_kim" not in page and "nosteam_ned" in page
    assert page.count("typed, not proven") == 2 and "Steam sign-in" in page
    assert "SteamID check" in client.get("/admin/registration").text
    assert "Free agents listed with a typed SteamID" not in page       # the control for below


def test_the_staff_check_lists_free_agents_whose_steamid_was_typed(client, steam, sdb, monkeypatch):
    monkeypatch.setattr(roster_history, "league_history", lambda ids: {i: None for i in ids})
    for did, alias, sid, at in ((PLAYER, "typed_ted", STEAM_B, None),
                                (OTHER, "proven_pat", STEAM_C, "2027-01-01 00:00:00")):
        sdb.execute("INSERT INTO lan_free_agents (edition, discord_id, display_name, steam_id, "
                    "steam_verified_at, role) VALUES (?,?,?,?,?,'Rifle')",
                    ("denver-2027", did, alias, sid, at))
    sign_in(client, ADMIN, "staff")
    page = client.get("/admin/registration/steam-check").text
    assert "Free agents listed with a typed SteamID" in page
    assert "typed_ted" in page and "proven_pat" not in page


def test_an_unreadable_league_is_reported_as_not_checked_never_as_known(client, steam, sdb,
                                                                       monkeypatch):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    monkeypatch.setattr(roster_history, "league_history", lambda ids: {i: None for i in ids})
    check = steam_routes.unknown_to_league()
    assert check["unknown"] == [] and [p["display_name"] for p in check["unchecked"]] == ["cap"]


def test_the_steam_check_is_staff_only(client, steam):
    sign_in(client, CAPTAIN, "cap")
    assert client.get("/admin/registration/steam-check").status_code == 403


def test_the_migration_declares_what_the_tests_rely_on():
    from pathlib import Path
    sql = (Path(__file__).resolve().parent.parent / "migrations" / "0030_steam_openid.sql").read_text()
    assert "ADD COLUMN steam_verified_at TIMESTAMP NULL" in sql
    assert "PRIMARY KEY (nonce)" in sql and "ascii_bin" in sql
