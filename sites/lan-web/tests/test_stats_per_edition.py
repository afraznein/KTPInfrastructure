"""`stats_published` is one row per edition, and only the running edition waits.

The failure this guards: with a new edition running, one global flag either
blanked the past edition's board (flag off) or published the new edition's
scoreboards the moment they loaded (flag on). Every absence assertion is paired
with a control that finds the same needle where it belongs."""
import importlib
import importlib.util
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, seeding, site_gate, stat_awards
from conftest import sign_in

CURRENT, PAST = "denver-2027", "philly-2026"
DID = 218890328273321984
PAST_STAT = "past-stat-7731"
NEW_STAT = "new-stat-5519"
UPLOAD = "upload-row-2260"
SITE = Path(__file__).resolve().parents[2] / "wsdod-lan-2026"

PAST_PAGE = """<!doctype html>
<html><head><title>Philly 2026</title></head>
<body data-stats="on" data-edition="philly-2026">
<section id="results">PAST RESULTS</section>
<script id="editions" type="application/json">{"default":"philly-2026","editions":\
{"philly-2026":{"statsPublished":true}}}</script>
<script id="lan-data" type="application/json">{"v":"%s"}</script>
<script id="uploads" type="application/json">{"v":"past-upload"}</script>
</body></html>
""" % PAST_STAT

NEW_PAGE = """<!doctype html>
<html><head><title>LAN 2027</title></head>
<body data-stats="on" data-edition="denver-2027">
<section id="results">NEW RESULTS</section>
<script id="editions" type="application/json">{"default":"denver-2027","editions":\
{"denver-2027":{"statsPublished":true}}}</script>
<script id="lan-data-2027" type="application/json">{"v":"%s"}</script>
<script id="uploads" type="application/json">{"v":"%s"}</script>
</body></html>
""" % (NEW_STAT, UPLOAD)

MANIFEST = ('{"denver-2027":["lan-data-2027"],'
            '"philly-2026":["lan-data","lanboard-data","player-names"]}')


def _running(monkeypatch, edition=CURRENT, **kw):
    s = replace(config.settings, edition=edition, **kw)
    monkeypatch.setattr(config, "settings", s)
    monkeypatch.setattr(site_gate, "settings", s)


def _site(tmp_path, monkeypatch, manifest=True):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(NEW_PAGE, encoding="utf-8")
    (dist / "2026").mkdir()
    (dist / "2026" / "index.html").write_text(PAST_PAGE, encoding="utf-8")
    if manifest:
        (dist / "assets" / "stats-blocks.json").write_text(MANIFEST, encoding="utf-8")
    _running(monkeypatch, site_dir=str(dist), site_mount="/2026", site_at_root=True)
    site_gate._cache.clear()
    import app.main
    return TestClient(importlib.reload(app.main).app)


@pytest.fixture
def flags(fake_db):
    fake_db.flags = {}
    fake_db.admins = []
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_settings WHERE k",
                lambda p: {"v": fake_db.flags[p[0]]} if p[0] in fake_db.flags else None)
    return fake_db


@pytest.fixture
def site(tmp_path, monkeypatch, flags):
    return _site(tmp_path, monkeypatch)


def as_staff(fdb, client):
    fdb.admins = [{"discord_id": DID, "label": "nein"}]
    sign_in(client, DID)


# ── the flag's key ────────────────────────────────────────────────────────
def test_the_flag_is_stored_under_the_running_edition(monkeypatch):
    _running(monkeypatch)
    assert seeding.flag_key("stats_published") == f"stats_published:{CURRENT}"
    assert seeding.flag_key("stats_published", PAST) == f"stats_published:{PAST}"
    assert seeding.flag_key("awards_published") == f"awards_published:{CURRENT}"
    assert seeding.flag_key("awards_published", PAST) == f"awards_published:{PAST}"
    assert seeding.flag_key("schedule_sat_published") == f"schedule_sat_published:{CURRENT}"
    assert seeding.flag_key("schedule_sat_published", PAST) == f"schedule_sat_published:{PAST}"


def test_the_old_global_row_publishes_nothing(flags, monkeypatch):
    _running(monkeypatch)
    flags.flags["stats_published"] = "1"
    assert not seeding.stats_public(CURRENT)
    flags.flags[f"stats_published:{CURRENT}"] = "1"
    assert seeding.stats_public(CURRENT)


def test_a_past_edition_is_public_whatever_the_flag_says(flags, monkeypatch):
    _running(monkeypatch)
    assert seeding.stats_public(PAST)
    assert not seeding.stats_public(CURRENT)
    assert not seeding.stats_public(None) and not seeding.stats_public("")


# ── the site gate ─────────────────────────────────────────────────────────
def test_the_past_editions_board_stays_public_while_the_new_one_waits(site):
    body = site.get("/2026/").text
    assert PAST_STAT in body and 'data-stats="on"' in body
    assert NEW_STAT not in site.get("/").text


def test_the_new_editions_stats_block_is_withheld_and_its_event_data_is_not(site):
    body = site.get("/").text
    assert NEW_STAT not in body and 'id="lan-data-2027"' not in body
    assert UPLOAD in body and "NEW RESULTS" in body
    assert '<body data-stats="off" data-edition="denver-2027">' in body


def test_publishing_the_new_edition_releases_its_block(site, flags):
    flags.flags[f"stats_published:{CURRENT}"] = "1"
    assert NEW_STAT in site.get("/").text


def test_the_old_global_row_does_not_release_the_new_block(site, flags):
    flags.flags["stats_published"] = "1"
    assert NEW_STAT not in site.get("/").text


def test_staff_see_the_new_block_unpublished(site, flags):
    as_staff(flags, site)
    assert NEW_STAT in site.get("/").text


def test_without_a_manifest_the_running_editions_page_loses_every_data_block(
        tmp_path, monkeypatch, flags):
    client = _site(tmp_path, monkeypatch, manifest=False)
    body = client.get("/").text
    assert client.get("/").status_code == 200
    assert NEW_STAT not in body and UPLOAD not in body
    assert 'id="editions"' in body and "NEW RESULTS" in body
    assert PAST_STAT in client.get("/2026/").text


def test_a_strip_that_misses_a_listed_block_refuses_to_serve(site, monkeypatch):
    monkeypatch.setattr(site_gate, "_drop_blocks", lambda html: html)
    r = site.get("/")
    assert r.status_code == 503 and NEW_STAT not in r.text
    assert site.get("/2026/").status_code == 200


# ── the build's ownership map ─────────────────────────────────────────────
@pytest.fixture(scope="module")
def build_site():
    spec = importlib.util.spec_from_file_location("build_site_owned", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_derived_list_is_the_one_the_gate_used_to_hard_code(build_site):
    blocks = build_site.stats_blocks()
    assert blocks["philly-2026"] == ["lan-data", "lanboard-data", "player-names"]
    assert blocks["denver-2027"] == []
    assert set(blocks) == set(build_site.OWNED)


def test_a_new_owned_block_is_gated_until_declared_event_data(build_site, monkeypatch):
    monkeypatch.setitem(build_site.OWNED, "denver-2027", ["lan-data-2027", "uploads"])
    assert build_site.stats_blocks()["denver-2027"] == ["lan-data-2027"]


def test_the_build_writes_the_file_the_gate_reads():
    src = (SITE / "build_site.py").read_text(encoding="utf-8")
    assert '"assets", "stats-blocks.json"' in src
    assert site_gate.MANIFEST == "assets/stats-blocks.json"


# ── the stats APIs ────────────────────────────────────────────────────────
MATCHES = {"past-key": {"match_key": "past-key", "edition": PAST, "day": "08-02",
                        "map_name": "anzio", "team_a": "A", "team_b": "B", "closed": 1},
           "new-key": {"match_key": "new-key", "edition": CURRENT, "day": "07-31",
                       "map_name": "anzio", "team_a": "C", "team_b": "D", "closed": 1}}


@pytest.fixture
def api(flags, monkeypatch, client):
    _running(monkeypatch)
    flags.add("FROM lan_matches WHERE match_key", lambda p: MATCHES.get(p[0]))
    flags.add("FROM lan_match_scoreboard WHERE match_key", [])
    flags.add("FROM lan_players p JOIN lan_teams t", [])
    flags.add("FROM lan_player_aliases", [])
    monkeypatch.setattr(stat_awards, "board", lambda *a, **k: ["read"])
    return client


def test_a_past_editions_match_scoreboard_is_public(api):
    b = api.get("/api/stats/match/past-key").json()
    assert b["published"] is True and b["match"]["key"] == "past-key"


def test_the_running_editions_match_scoreboard_waits(api, flags):
    assert api.get("/api/stats/match/new-key").json() == {
        "published": False, "match": None, "players": []}
    flags.flags[f"stats_published:{CURRENT}"] = "1"
    assert api.get("/api/stats/match/new-key").json()["published"] is True


def test_a_past_editions_match_awards_are_public(api):
    b = api.get(f"/api/awards/candidates?edition={PAST}&match=past-key").json()
    assert b["published"] is True and b["awards"] == ["read"]


def test_the_running_editions_match_awards_wait(api, flags):
    q = f"/api/awards/candidates?edition={CURRENT}&match=new-key"
    assert api.get(q).json() == {"published": False, "awards": []}
    flags.flags[f"stats_published:{CURRENT}"] = "1"
    assert api.get(q).json()["awards"] == ["read"]


def test_a_match_award_request_naming_no_edition_waits(api):
    assert api.get("/api/awards/candidates?match=new-key").json() == {
        "published": False, "awards": []}


# ── the staff switch ──────────────────────────────────────────────────────
def test_the_staff_toggle_writes_and_audits_the_running_editions_row(flags, monkeypatch, client):
    _running(monkeypatch)
    as_staff(flags, client)
    r = client.post("/admin/publish", data={"flag": "stats_published", "publish": "1"},
                    follow_redirects=False)
    assert r.status_code == 303
    key = f"stats_published:{CURRENT}"
    assert [p for sql, p in flags.writes if sql.startswith("INSERT INTO lan_settings")] == [
        (key, "1")]
    audit = [p for sql, p in flags.writes if sql.startswith("INSERT INTO lan_admin_audit")]
    assert [(p[2], p[3], p[4], p[5]) for p in audit] == [("publish_flag", key, "0", "1")]


# ── the migration ─────────────────────────────────────────────────────────
def test_the_migration_carries_the_flag_to_both_editions_and_keeps_the_old_row():
    sql = (Path(__file__).resolve().parents[1] / "migrations" /
           "0029_stats_published_per_edition.sql").read_text(encoding="utf-8")
    from migrate import split_statements
    stmts = split_statements(sql)
    assert len(stmts) == 1
    flat = " ".join(stmts[0].split())
    assert flat.startswith("INSERT IGNORE INTO lan_settings")
    assert "'philly-2026'" in flat and "'denver-2027'" in flat
    assert "FROM lan_teams" in flat and "WHERE s.k = 'stats_published'" in flat
    assert "DELETE" not in flat.upper()
