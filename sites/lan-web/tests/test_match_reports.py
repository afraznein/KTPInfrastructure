"""Generated match reports: the publish gate, the nightly batch, and the shaping.

The gate is asserted on served bytes, and the unpublished case registers no
fake rule for either report table, so any read before the flag check fails the
test instead of passing quietly. Every identifier here is synthetic."""
import datetime as dt
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import config, match_reports, report_build, site_gate
from conftest import sign_in

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_lan_reports as batch  # noqa: E402

DID = 218890328273321984
KEY = "1900000000-KTP1"
DAY = dt.date(2027, 7, 31)
EDITION = "denver-2027"
GEN = report_build.load_generator()

# Synthetic SteamIDs in both spellings the stats DB uses; none may reach output.
STEAM = {101: "STEAM_0:1:900001", 102: "0:900002", 201: "STEAM_0:0:900003",
         202: "0:900004"}
ROSTER = {
    "1:900001": {"name": "Ash", "team": "Red Squad"},
    "0:900002": {"name": "Birch", "team": "Red Squad"},
    "0:900003": {"name": "Cedar", "team": "Blue Squad"},
    "0:900004": {"name": "Dogwood", "team": "Blue Squad"},
}


def match_rows(assists=None):
    return {
        "halves": [
            {"half": 1, "map_name": "anzio", "start_time": "x", "end_time": "y", "secs": 1200},
            {"half": 2, "map_name": "anzio", "start_time": "x", "end_time": "y", "secs": 1210},
        ],
        "players": [{"player_id": pid, "team": 1 if pid < 200 else 2,
                     "steam_id": STEAM[pid], "player_name": f"ingame{pid}"} for pid in STEAM],
        "stats": [
            {"player_id": 101, "half": 1, "kills": 6, "deaths": 3, "headshots": 1,
             "team_kills": 0, "suicides": 0, "damage": 700},
            {"player_id": 102, "half": 1, "kills": 2, "deaths": 4, "headshots": 0,
             "team_kills": 1, "suicides": 0, "damage": 300},
            {"player_id": 201, "half": 1, "kills": 4, "deaths": 4, "headshots": 2,
             "team_kills": 0, "suicides": 1, "damage": 500},
            {"player_id": 202, "half": 2, "kills": 3, "deaths": 4, "headshots": 0,
             "team_kills": 0, "suicides": 0, "damage": 350},
        ],
        "statsme": [
            {"player_id": 101, "half": 1, "weapon": "garand", "shots": 40, "hits": 12,
             "headshots": 1, "damage": 700, "kills": 6},
            {"player_id": 102, "half": 1, "weapon": "thompson", "shots": 60, "hits": 15,
             "headshots": 0, "damage": 300, "kills": 3},
            {"player_id": 201, "half": 1, "weapon": "kar", "shots": 30, "hits": 9,
             "headshots": 2, "damage": 500, "kills": 4},
            {"player_id": 202, "half": 2, "weapon": "garand", "shots": 20, "hits": 5,
             "headshots": 0, "damage": 350, "kills": 3},
            {"player_id": 101, "half": 2, "weapon": "kar", "shots": 10, "hits": 0,
             "headshots": 0, "damage": 0, "kills": 0},
        ],
        "statsme2": [{"player_id": 101, "weapon": "garand", "head": 1, "chest": 4,
                      "stomach": 2, "arms": 3, "legs": 2}],
        "captures": [{"player_id": 101, "n": 2}],
        "assists": assists if assists is not None else [
            {"player_id": 102, "n": 4}, {"player_id": 201, "n": 1}],
        "breaks": [{"player_id": 202, "n": 1}],
        "frags": [
            {"killer_id": 101, "victim_id": 201, "n": 4, "hs": 1},
            {"killer_id": 101, "victim_id": 202, "n": 2, "hs": 0},
            {"killer_id": 201, "victim_id": 101, "n": 3, "hs": 2},
            {"killer_id": 999, "victim_id": 101, "n": 1, "hs": 0},
        ],
        "teamkills": [{"killer_id": 102, "victim_id": 101, "n": 1}],
    }


def build(rows=None, roster=None):
    return report_build.build_report(KEY, rows or match_rows(),
                                     ROSTER if roster is None else roster, GEN)


# ── shaping ─────────────────────────────────────────────────────────────
def test_report_builds_with_all_three_sections_and_no_steam_ids():
    report, summary = build()
    assert report["contract_version"] == "1.3.0"
    assert [t["display_name"] for t in report["teams"]] == ["Red Squad", "Blue Squad"]
    assert {p["name"] for p in report["players"]} == {"Ash", "Birch", "Cedar", "Dogwood"}
    assert report["weapons"] and report["duels"]
    blob = json.dumps(report)
    for steam in list(STEAM.values()) + list(ROSTER):
        assert steam not in blob
    assert "ingame" not in blob
    assert summary["fallback_names"] == []


def test_assists_come_from_the_per_kill_feed():
    report, _ = build()
    assists = {p["name"]: p["assists"] for p in report["players"]}
    assert assists == {"Ash": 0, "Birch": 4, "Cedar": 1, "Dogwood": 0}
    assert "hud_kill_assists" in report_build.QUERIES["assists"]
    assert "hud_player_stats" not in " ".join(report_build.QUERIES.values())


def test_sides_are_read_off_the_weapons():
    report, _ = build()
    sides = {t["team_key"]: [s["side"] for s in t["side_by_half"]] for t in report["teams"]}
    assert sides["team_a"][0] == "allies" and sides["team_b"][0] == "axis"


def test_team_kills_are_kept_apart_from_cross_team_duels():
    report, _ = build()
    tk = [d for d in report["duels"] if not d["cross_team"]]
    assert [(d["killer_name"], d["victim_name"], d["kills"]) for d in tk] == [("Birch", "Ash", 1)]
    grid = match_reports.duel_grid(report)
    assert grid["rows"] == ["Ash", "Birch"] and grid["cols"] == ["Cedar", "Dogwood"]
    assert grid["cells"][0] == [(4, 3), (2, 0)]


def test_a_rejected_alias_falls_back_and_the_match_still_builds():
    roster = dict(ROSTER)
    roster["0:900003"] = {"name": "Elo King", "team": "Blue Squad"}
    rows = match_rows()
    for p in rows["players"]:
        if p["player_id"] == 201:
            p["player_name"] = "Rating Kid"
    report, summary = build(rows, roster)
    names = {p["name"] for p in report["players"]}
    assert "Elo King" not in names and "Player 3" in names
    assert {"Ash", "Birch", "Dogwood"} <= names
    assert summary["fallback_names"] == ["player 3"]
    duel_names = {d["killer_name"] for d in report["duels"]} | {d["victim_name"] for d in report["duels"]}
    assert "Player 3" in duel_names


def test_an_unrostered_player_uses_the_in_game_name():
    roster = {k: v for k, v in ROSTER.items() if k != "0:900004"}
    report, summary = build(roster=roster)
    assert "ingame202" in {p["name"] for p in report["players"]}
    assert summary["fallback_names"] == []


def test_a_rejected_team_name_falls_back_to_a_generic_label():
    roster = {k: dict(v, team="Rating Squad") if v["team"] == "Blue Squad" else v
              for k, v in ROSTER.items()}
    report, summary = build(roster=roster)
    assert report["teams"][1]["display_name"] == "Team B"
    assert "team_b" in summary["fallback_names"]


def test_an_unfinished_half_is_refused():
    rows = match_rows()
    rows["halves"][1]["end_time"] = None
    with pytest.raises(report_build.MatchShapeError):
        build(rows)


# ── the nightly batch ───────────────────────────────────────────────────
class FakeStats:
    def __init__(self, live=0, open_halves=0, rows=None):
        self.live, self.open_halves = live, open_halves
        self.rows = rows or {KEY: match_rows()}
        self.reads = []

    def live_halves(self):
        return self.live

    def day_matches(self, day):
        return [{"match_id": k, "open_halves": self.open_halves} for k in self.rows]

    def match_rows(self, match_id):
        self.reads.append(match_id)
        return self.rows[match_id]


@pytest.fixture
def ktp_lan(fake_db):
    fake_db.batch = None
    fake_db.add("FROM lan_players p JOIN lan_teams t", [
        {"id": n, "steam_id": "STEAM_0:" + k if k.startswith("1:") else k,
         "display_name": v["name"], "team": v["team"]}
        for n, (k, v) in enumerate(ROSTER.items(), start=1)])
    fake_db.add("FROM lan_player_aliases", [])
    fake_db.add("FROM lan_report_batches WHERE edition", lambda p: fake_db.batch)
    return fake_db


def test_the_batch_refuses_while_a_match_is_live(ktp_lan):
    stats = FakeStats(live=1)
    with pytest.raises(batch.Refused, match="live"):
        batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert stats.reads == [] and ktp_lan.txns == []


def test_the_batch_refuses_a_day_with_an_unfinished_match(ktp_lan):
    with pytest.raises(batch.Refused, match="unfinished"):
        batch.run_build(FakeStats(open_halves=1), DAY, EDITION, rerun=False,
                        dry_run=False, generator=GEN)
    assert ktp_lan.txns == []


def test_the_batch_is_idempotent_and_replaces_the_whole_day(ktp_lan):
    batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    first = list(ktp_lan.writes)
    assert len(ktp_lan.txns) == 1
    statements = ktp_lan.txns[0]
    assert statements[0].startswith("INSERT INTO lan_report_batches")
    assert "released_at=NULL" in statements[0]
    assert statements[1].startswith("DELETE FROM lan_match_reports WHERE edition")
    assert statements[2].startswith("INSERT INTO lan_match_reports")

    ktp_lan.batch = {"edition": EDITION, "day": DAY, "released_at": "2027-07-31 23:00:00"}
    with pytest.raises(batch.Refused, match="--rerun"):
        batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert len(ktp_lan.txns) == 1

    batch.run_build(FakeStats(), DAY, EDITION, rerun=True, dry_run=False, generator=GEN)
    assert len(ktp_lan.txns) == 2
    assert ktp_lan.writes[len(first):] == first
    payload = first[2][1][7]
    assert json.loads(payload)["match"]["match_id"] == KEY
    for steam in STEAM.values():
        assert steam not in payload


def test_dry_run_writes_nothing(ktp_lan):
    built = batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=True, generator=GEN)
    assert len(built["reports"]) == 1 and ktp_lan.writes == []


def test_one_bad_match_does_not_sink_the_batch(ktp_lan):
    broken = match_rows()
    broken["players"] = [p for p in broken["players"] if p["team"] == 1]
    stats = FakeStats(rows={KEY: match_rows(), "1900000001-KTP2": broken})
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert [r["match_key"] for r in built["reports"]] == [KEY]
    assert [f["match_key"] for f in built["failed"]] == ["1900000001-KTP2"]
    assert json.loads(ktp_lan.writes[0][1][3]) == ["1900000001-KTP2"]


def test_release_needs_a_name(ktp_lan):
    ktp_lan.batch = {"edition": EDITION, "day": DAY, "released_at": None}
    with pytest.raises(batch.Refused, match="--by"):
        batch.release(EDITION, DAY, "  ")
    batch.release(EDITION, DAY, "staff")
    assert ktp_lan.writes[-1][0].startswith("UPDATE lan_report_batches SET released_at=CURRENT_TIMESTAMP")


# ── the pages and their gate ────────────────────────────────────────────
URLS = ["/reports/", f"/reports/{KEY}/", f"/reports/{KEY}/weapons/", f"/reports/{KEY}/duels/"]


@pytest.fixture
def pages(fake_db):
    report, _ = build()
    fake_db.flags = {}
    fake_db.admins = []
    fake_db.released = None
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_settings WHERE k",
                lambda p: {"v": fake_db.flags[p[0]]} if p[0] in fake_db.flags else None)

    def row(params, sql_released):
        if fake_db.released is None and sql_released:
            return None
        return {"match_key": KEY, "edition": EDITION, "day": DAY, "map_name": "dod_anzio",
                "team_a": "Red Squad", "team_b": "Blue Squad", "contract_version": "1.3.0",
                "payload": json.dumps(report), "released_at": fake_db.released}

    fake_db.report_rule = row
    return fake_db


def arm_report_tables(fdb):
    fdb.add("WHERE r.match_key=%s AND b.released_at IS NOT NULL", lambda p: fdb.report_rule(p, True))
    fdb.add("WHERE r.match_key=%s", lambda p: fdb.report_rule(p, False))
    fdb.add("WHERE 1=1 AND b.released_at IS NOT NULL",
            lambda p: [] if fdb.released is None else [fdb.report_rule(p, False)])
    fdb.add("WHERE 1=1 ORDER BY", lambda p: [fdb.report_rule(p, False)])


@pytest.mark.parametrize("url", URLS)
def test_unpublished_reports_404_for_the_public_before_any_read(client, pages, url):
    response = client.get(url)
    assert response.status_code == 404
    assert "Ash" not in response.text


@pytest.mark.parametrize("url", URLS[1:])
def test_published_and_released_reports_are_public(client, pages, url):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    response = client.get(url)
    assert response.status_code == 200
    assert "Red Squad" in response.text
    assert "Staff preview" not in response.text
    assert response.headers["cache-control"] == "private, no-store"


def test_section_pages_carry_their_section(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    assert "Head to head" in client.get(f"/reports/{KEY}/duels/").text
    assert "Head / Chest" in client.get(f"/reports/{KEY}/weapons/").text
    box = client.get(f"/reports/{KEY}/").text
    assert "Dogwood" in box and "+3" in box


def test_published_but_unreleased_is_hidden_from_the_public(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    assert client.get(f"/reports/{KEY}/").status_code == 404
    index = client.get("/reports/")
    assert index.status_code == 200 and "Red Squad" not in index.text


def test_staff_preview_unpublished_and_unreleased(client, pages):
    arm_report_tables(pages)
    pages.admins = [{"discord_id": DID, "label": "staff"}]
    sign_in(client, DID)
    response = client.get(f"/reports/{KEY}/")
    assert response.status_code == 200
    assert "Staff preview" in response.text and "Ash" in response.text
    assert "unreleased" in client.get("/reports/").text


def test_unknown_report_is_404(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    pages.report_rule = lambda p, released: None
    assert client.get("/reports/1900000009-KTP9/").status_code == 404


def test_report_routes_are_app_routes_not_site_files():
    from app.main import app
    assert app.url_path_for("match_reports_index") == "/reports/"
    for name, suffix in (("match_report_box", ""), ("match_report_weapons", "weapons/"),
                         ("match_report_duels", "duels/")):
        assert app.url_path_for(name, match_key=KEY) == f"/reports/{KEY}/{suffix}"


# ── the site gate follows LAN_EDITION ───────────────────────────────────
PAGE = """<!doctype html><html><head></head><body data-stats="on" data-edition="{ed}">
<script id="editions" type="application/json">{{"editions":{{"{ed}":{{"statsPublished":true}}}}}}</script>
<script id="lan-data" type="application/json">{{"x":1}}</script></body></html>"""


def test_the_site_gate_governs_the_configured_edition(monkeypatch):
    monkeypatch.setattr(site_gate, "settings", replace(config.settings, edition=EDITION))
    assert site_gate.gated_edition() == EDITION
    stripped = site_gate.withhold(PAGE.format(ed=EDITION))
    assert 'id="lan-data"' not in stripped and 'data-stats="off"' in stripped
    other = site_gate.withhold(PAGE.format(ed="philly-2026"))
    assert 'data-stats="on"' in other


def test_the_site_gate_default_is_still_philly_2026(monkeypatch):
    monkeypatch.setattr(site_gate, "settings", replace(config.settings, edition="philly-2026"))
    assert 'data-stats="off"' in site_gate.withhold(PAGE.format(ed="philly-2026"))
