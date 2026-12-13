"""The 2027 edition's key is philly-2027. The retired denver-2027 still reaches it:
old links get a 301, readers and the env map it, and migration 0041 moves the rows."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, report_stats
from app.legacy_editions import LegacyEditionRedirectMiddleware, legacy_location
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "0041_philly_2027_edition_key.sql"
CHECK = ROOT / "tools" / "check_0041_philly_2027_key.sql"
OLD, NEW = "denver-2027", "philly-2027"


def test_the_retired_key_maps_to_the_new_one():
    assert config.canonical_edition(OLD) == NEW
    assert config.canonical_edition(NEW) == NEW
    assert config.canonical_edition("philly-2026") == "philly-2026"


def test_readers_that_take_a_key_from_a_url_map_it():
    assert config.asked_edition(OLD) == NEW
    assert config.asked_edition(" " + OLD + " ") == NEW
    assert report_stats.edition_or_current(OLD) == NEW
    assert report_stats.edition_or_current("philly-2026") == "philly-2026"


@pytest.mark.parametrize("path,query,want", [
    ("/stats", "edition=denver-2027", "/stats?edition=philly-2027"),
    ("/stats", "edition=denver-2027&sort=kd", "/stats?edition=philly-2027&sort=kd"),
    ("/api/photos", "sort=x&edition=denver-2027", "/api/photos?sort=x&edition=philly-2027"),
])
def test_a_url_naming_the_retired_key_is_rewritten(path, query, want):
    assert legacy_location(path, query) == want


@pytest.mark.parametrize("query", ["", "edition=philly-2027", "edition=philly-2026",
                                   "sort=denver-2027", "edition="])
def test_other_urls_are_left_alone(query):
    assert legacy_location("/stats", query) is None


@pytest.mark.parametrize("url,want", [
    ("/stats?edition=denver-2027&sort=kd", "/stats?edition=philly-2027&sort=kd"),
    ("/api/photos?edition=denver-2027", "/api/photos?edition=philly-2027"),
    ("/api/awards/candidates?edition=denver-2027&match=QF1",
     "/api/awards/candidates?edition=philly-2027&match=QF1"),
])
def test_an_old_link_gets_a_permanent_redirect(url, want):
    r = TestClient(app).get(url, follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["location"] == want


def test_a_post_naming_the_retired_key_is_not_redirected():
    r = TestClient(app).post("/api/awards/staff-vote?edition=denver-2027", json={},
                             follow_redirects=False)
    assert r.status_code != 301


# ── the migration ─────────────────────────────────────────────────────────
def _edition_tables():
    """Every table some migration up to 0041 gives an edition column, read off the
    files. A table created after 0041 never held the old key, so it has nothing to move."""
    tables, current = set(), None
    for f in sorted((ROOT / "migrations").glob("*.sql")):
        if f.name > MIGRATION.name:
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            m = re.search(r"(?:CREATE TABLE(?: IF NOT EXISTS)?|ALTER TABLE)\s+(lan_\w+)", line, re.I)
            if m:
                current = m.group(1)
            if re.match(r"\s*(ADD COLUMN\s+)?edition\s+VARCHAR", line, re.I):
                tables.add(current)
    return tables


def _statements():
    from migrate import split_statements
    return [" ".join(s.split()) for s in split_statements(MIGRATION.read_text(encoding="utf-8"))]


def test_the_table_scan_finds_the_known_tables():
    found = _edition_tables()
    assert {"lan_teams", "lan_players", "lan_editions", "lan_veto"} <= found
    assert len(found) >= 24, sorted(found)


def test_every_edition_table_is_moved():
    moved = set()
    for s in _statements():
        m = re.match(r"UPDATE (lan_\w+) SET edition = 'philly-2027' WHERE edition = 'denver-2027'$", s)
        if m:
            moved.add(m.group(1))
    moved.add("lan_report_batches")
    assert _edition_tables() <= moved, sorted(_edition_tables() - moved)


def test_the_rename_runs_in_one_transaction():
    stmts = _statements()
    start, end = stmts.index("START TRANSACTION"), stmts.index("COMMIT")
    writes = [i for i, s in enumerate(stmts)
              if s.startswith(("UPDATE", "DELETE", "INSERT INTO lan_"))]
    assert writes and all(start < i < end for i in writes)
    refusals = [i for i, s in enumerate(stmts) if s.startswith("INSERT INTO mig0041_refused")]
    assert len(refusals) == 2 and all(i < min(writes) for i in refusals)


def test_every_write_touches_only_old_key_rows():
    for s in _statements():
        if s.startswith(("UPDATE", "DELETE")):
            assert "denver-2027" in s.split(" WHERE ", 1)[1], s


def test_the_settings_keys_are_renamed_in_place():
    [upd] = [s for s in _statements() if s.startswith("UPDATE lan_settings")]
    assert "REPLACE(k, ':denver-2027', ':philly-2027')" in upd
    assert "k LIKE '%:denver-2027'" in upd and "k LIKE '%:denver-2027:%'" in upd


def test_the_check_covers_every_edition_table():
    sql = CHECK.read_text(encoding="utf-8")
    for t in _edition_tables():
        assert f"FROM {t} WHERE edition = 'denver-2027'" in sql, t
        assert f"FROM {t} WHERE edition = 'philly-2027'" in sql, t


def _raw_location(middleware_cls, path, query):
    """Drive the middleware with the raw path uvicorn passes; a test client would read '//x' as a host."""
    import asyncio
    sent = []

    async def inner(scope, receive, send):
        sent.append({"type": "http.response.start", "status": 200, "headers": []})

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b""}

    scope = {"type": "http", "method": "GET", "path": path, "query_string": query.encode()}
    asyncio.run(middleware_cls(inner)(scope, receive, send))
    start = sent[0]
    headers = dict(start["headers"])
    return start["status"], headers.get(b"location", b"").decode()


@pytest.mark.parametrize("path", ["//evil.example/x", "///evil.example/x", "//evil.example"])
def test_a_double_slash_path_stays_on_this_site(path):
    status, location = _raw_location(LegacyEditionRedirectMiddleware, path, "edition=denver-2027")
    assert status == 301
    assert location.startswith("/") and not location.startswith("//"), location
