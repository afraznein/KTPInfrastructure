"""The report gate covers only the current edition. A past edition's released
reports stay public whatever stats_published says; its unreleased batches do
not. The report queries run for real against SQLite, so the visibility rule is
tested as SQL rather than as a substring match. Every identifier is synthetic."""
import json
import sqlite3
from dataclasses import replace

import pytest

from app import config, db
from conftest import sign_in
from test_match_reports import build

DID = 100000000000000001
CURRENT, PAST = "denver-2027", "philly-2026"
NEW_KEY, OLD_KEY, HELD_KEY = "1900000100-KTP1", "1800000100-KTP1", "1800000200-KTP2"


def payload(team_a, team_b):
    report, _ = build()
    report["teams"][0]["display_name"], report["teams"][1]["display_name"] = team_a, team_b
    return json.dumps(report)


REPORTS = [
    # key, edition, day, team_a, team_b
    (NEW_KEY, CURRENT, "2027-07-31", "Current Red", "Current Blue"),
    (OLD_KEY, PAST, "2026-08-01", "Past Red", "Past Blue"),
    (HELD_KEY, PAST, "2026-08-02", "Held Red", "Held Blue"),
]
BATCHES = [
    (CURRENT, "2027-07-31", "2027-07-31 23:00:00"),
    (PAST, "2026-08-01", "2026-08-01 23:00:00"),
    (PAST, "2026-08-02", None),
]


@pytest.fixture
def reports(fake_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, edition=CURRENT))
    lite = sqlite3.connect(":memory:", check_same_thread=False)
    lite.row_factory = sqlite3.Row
    lite.executescript(
        "CREATE TABLE lan_report_batches (edition TEXT NOT NULL, day TEXT NOT NULL, "
        "released_at TEXT, PRIMARY KEY (edition, day));"
        "CREATE TABLE lan_match_reports (match_key TEXT PRIMARY KEY, edition TEXT NOT NULL, "
        "day TEXT NOT NULL, map_name TEXT, team_a TEXT, team_b TEXT, "
        "contract_version TEXT, payload TEXT, schedule_id INTEGER, bracket_id INTEGER);")
    lite.executemany("INSERT INTO lan_report_batches VALUES (?,?,?)", BATCHES)
    lite.executemany("INSERT INTO lan_match_reports (match_key, edition, day, map_name, team_a, "
                     "team_b, contract_version, payload) VALUES (?,?,?,?,?,?,?,?)",
                     [(k, e, d, "dod_anzio", a, b, "1.3.0", payload(a, b))
                      for k, e, d, a, b in REPORTS])

    def run(sql, params):
        return [dict(r) for r in lite.execute(sql.replace("%s", "?"), tuple(params or ()))]

    fake_db.flags, fake_db.admins = {}, []
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_settings WHERE k",
                lambda p: {"v": fake_db.flags[p[0]]} if p[0] in fake_db.flags else None)
    one, many = db.query_one, db.query_all

    def query_one(sql, params=None):
        if "lan_match_reports" in sql:
            rows = run(sql, params)
            return rows[0] if rows else None
        return one(sql, params)

    def query_all(sql, params=None):
        return run(sql, params) if "lan_match_reports" in sql else many(sql, params)

    monkeypatch.setattr(db, "query_one", query_one)
    monkeypatch.setattr(db, "query_all", query_all)
    return fake_db


def pages(key):
    return [f"/reports/{key}/", f"/reports/{key}/weapons/", f"/reports/{key}/duels/"]


def test_unpublished_past_released_report_is_public(client, reports):
    index = client.get("/reports/")
    assert index.status_code == 200
    assert "Past Red" in index.text
    assert "Staff preview" not in index.text
    for url in pages(OLD_KEY):
        response = client.get(url)
        assert response.status_code == 200, url
        assert "Past Red" in response.text
        assert "Staff preview" not in response.text


def test_unpublished_current_edition_is_hidden_from_the_public(client, reports):
    assert "Current Red" not in client.get("/reports/").text
    for url in pages(NEW_KEY):
        response = client.get(url)
        assert response.status_code == 404, url
        assert "Current Red" not in response.text


def test_unreleased_past_batch_stays_hidden_from_the_public(client, reports):
    for flag in ("0", "1"):
        reports.flags[f"stats_published:{CURRENT}"] = flag
        assert "Held Red" not in client.get("/reports/").text
        for url in pages(HELD_KEY):
            assert client.get(url).status_code == 404, (flag, url)


def test_published_current_edition_released_report_shows(client, reports):
    reports.flags[f"stats_published:{CURRENT}"] = "1"
    index = client.get("/reports/").text
    assert "Current Red" in index and "Past Red" in index and "Held Red" not in index
    for url in pages(NEW_KEY):
        response = client.get(url)
        assert response.status_code == 200, url
        assert "Current Red" in response.text
        assert "Staff preview" not in response.text


def test_staff_see_everything_as_a_preview(client, reports):
    reports.admins = [{"discord_id": DID, "label": "staff"}]
    sign_in(client, DID)
    index = client.get("/reports/").text
    assert "Current Red" in index and "Past Red" in index and "Held Red" in index
    assert index.count("unreleased") == 1
    assert "Staff preview" in index
    for key in (NEW_KEY, HELD_KEY):
        response = client.get(f"/reports/{key}/")
        assert response.status_code == 200
        assert "Staff preview" in response.text
    assert "Staff preview" not in client.get(f"/reports/{OLD_KEY}/").text


def test_the_gate_follows_lan_edition(client, reports, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, edition=PAST))
    assert client.get(f"/reports/{OLD_KEY}/").status_code == 404
    assert client.get(f"/reports/{NEW_KEY}/").status_code == 200
