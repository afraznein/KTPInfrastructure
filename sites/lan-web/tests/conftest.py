"""Fixtures for the route-level tests: a real signed session cookie and a
stand-in for app.db, so the JSON API can be exercised without MySQL."""
import base64
import json
import re
import sqlite3

import itsdangerous
import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app


def as_mysql_errors(run, *args):
    """Run a SQLite call, re-raising its constraint errors the way PyMySQL words
    MySQL's, so the app's integrity_cause reads the same key names."""
    try:
        return run(*args)
    except sqlite3.IntegrityError as e:
        import pymysql
        msg = str(e)
        if "FOREIGN KEY" in msg:
            raise pymysql.err.IntegrityError(1452, "a foreign key constraint fails") from e
        m = re.search(r"UNIQUE constraint failed: (\w+)\.\w+(?:, \w+\.\w+)*", msg)
        cols = re.findall(r"\w+\.(\w+)", msg)
        table = m.group(1) if m else "t"
        key = f"uq_{table}_" + "_".join(c.replace("_id", "") for c in cols)
        raise pymysql.err.IntegrityError(1062, f"Duplicate entry for key '{table}.{key}'") from e


class FakeDB:
    """Answers queries by SQL substring. An unmatched query raises rather than
    returning empty — an empty answer is what a broken probe looks like."""

    def __init__(self):
        self.rules = []
        # Consulted after every test's own rules. A drawn schedule keeps the
        # event pages as they were before the not-yet-drawn placeholder existed.
        self.defaults = [("FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id", {"drawn": 1}),
                         # An uploader under both demo limits, as every demo test predating them assumed.
                         ("FROM lan_demos d JOIN lan_teams t", {"total": 0, "last_hour": 0}),
                         # No staff-set terms and no edition record: the environment's values apply.
                         ("SELECT s.k, s.v FROM lan_settings s", []),
                         ("FROM lan_editions WHERE edition=%s", None),
                         # No paid marks: the /admin run sheet counts unpaid players.
                         ("FROM lan_players p LEFT JOIN lan_invites i ON i.id = p.invite_id WHERE p.edition", []),
                         # No team marked as dropped.
                         ("WHERE action IN ('team_drop', 'team_return')", [])]
        self.writes = []
        self.txns = []

    def add(self, needle, result):
        """result may be a callable taking the query params."""
        self.rules.append((needle, result))
        return self

    def _match(self, sql, params):
        flat = " ".join(sql.split())
        for needle, result in self.rules + self.defaults:
            if needle in flat:
                return result(params) if callable(result) else result
        raise AssertionError(f"no fake rule for: {flat[:140]}")

    def query_one(self, sql, params=None):
        return self._match(sql, params)

    def query_all(self, sql, params=None):
        return self._match(sql, params)

    def execute(self, sql, params=None):
        self.writes.append((" ".join(sql.split()), params))
        return len(self.writes)

    def execute_all(self, statements):
        """One transaction in the app; here, the same writes list in order, and
        `txns` records the grouping — that is the property under test.

        Dispatches through db.execute rather than self.execute so a test that
        wraps the module function to model side effects still sees every write,
        whichever route wrote it."""
        stmts = list(statements)
        self.txns.append([" ".join(s.split()) for s, _ in stmts])
        first = None
        for sql, params in stmts:
            n = db.execute(sql, params)
            if first is None:
                first = n
        return first


def refuse_database():
    import pymysql
    raise pymysql.err.OperationalError(2003, "tests/ has no database: answer it with fake_db")


@pytest.fixture(autouse=True)
def no_real_database(monkeypatch):
    """Nothing here has a MySQL, so a read no fake answers fails at once, the way an
    unreachable server does, rather than after the ~2 s a refused connect takes on Windows."""
    monkeypatch.setattr(db, "_connect", refuse_database)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """The app swallows most network failures, so an unstubbed call is caught at
    teardown rather than left to the caller. TestClient has its own transport."""
    import urllib.request

    import httpx
    reached = []

    def refuse(req, *a, **k):
        reached.append(str(getattr(req, "full_url", None) or getattr(req, "url", req)))
        raise OSError("tests/ has no network: stub the call")

    async def refuse_async(self, req):
        return refuse(req)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, req: refuse(req))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse_async)
    yield reached
    assert not reached, f"a test reached for the network: {reached}"


@pytest.fixture
def fake_db(monkeypatch):
    f = FakeDB()
    monkeypatch.setattr(db, "query_one", f.query_one)
    monkeypatch.setattr(db, "query_all", f.query_all)
    monkeypatch.setattr(db, "execute", f.execute)
    monkeypatch.setattr(db, "execute_all", f.execute_all)
    return f


@pytest.fixture
def client():
    return TestClient(app)


class _BackdatedSigner(itsdangerous.TimestampSigner):
    """Signs a minute in the past. The server rejects a cookie whose age is below
    zero, so a wall clock that steps back between minting and the request would
    otherwise sign the test user out mid-test."""

    def get_timestamp(self) -> int:
        return super().get_timestamp() - 60


def _signed(session: dict) -> str:
    data = base64.b64encode(json.dumps(session).encode())
    return _BackdatedSigner(settings.secret_key).sign(data).decode()


def _mint(client, session: dict) -> None:
    client.cookies.set("session", _signed(session))


def session_of(client) -> dict:
    """The session the client currently holds, decoded."""
    # The app re-issues the cookie under its own domain; that copy is the live one.
    held = sorted((c for c in client.cookies.jar if c.name == "session"),
                  key=lambda c: bool(c.domain))
    if not held:
        return {}
    raw = held[-1].value
    return json.loads(base64.b64decode(
        itsdangerous.TimestampSigner(settings.secret_key).unsign(raw)))


def prove_steam(client, steam, age: int = 0) -> None:
    """Leave the session as a verified Steam sign-in would: the signed-in
    Discord account owns this SteamID. Call after sign_in."""
    import time
    from app import registration, steam_openid
    s = session_of(client)
    r = registration.normalize_steam_id(steam)
    assert r.ok, steam
    s[steam_openid.PROOF] = {"id64": r.steam_id64, "did": s["discord_id"],
                             "at": int(time.time()) - age}
    client.cookies.clear()
    _mint(client, s)


def sign_in(client, discord_id, discord_name="nein"):
    """Mint the cookie SessionMiddleware would have written after OAuth, so the
    id arrives as the int the session really stores."""
    client.cookies.set("session", _signed({"discord_id": discord_id, "discord_name": discord_name}))
