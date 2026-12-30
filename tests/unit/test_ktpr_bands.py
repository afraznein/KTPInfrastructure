"""Per-division KTPR placement: the weekly job's builder, the import guard and
the import command's routing. Offline; no host, no network."""
import argparse
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "mmr"))

import ktpr_bands as KB  # noqa: E402
from scripts import report_service  # noqa: E402
from scripts.ktpr_season import build_ktpr_v22  # noqa: E402

SCALE = {"kind": "floored_index", "floor": 50.0, "per_z": 15.0, "center": 100.0}
# Three a side, strongest first on each team.
TEAMS = (("A1", 1, 130.0), ("A2", 1, 115.0), ("A3", 1, 100.0),
         ("B1", 2, 110.0), ("B2", 2, 90.0), ("B3", 2, 70.0))


def report(division, players=TEAMS, started_at=None):
    return {"division": division, "started_at": started_at,
            "ktpr": {"status": "available", "definition_version": 3,
                     "display_scale": {"rating": dict(SCALE)},
                     "players": [{"name": n, "team": t, "rating": r} for n, t, r in players]}}


def document(reports=None):
    return KB.build_by_division(reports or [report("Gold")] * 5,
                                season_number=10, report_schema_version=46)


def test_places_each_player_inside_the_division():
    gold = document()["divisions"][0]
    assert (gold["name"], gold["played"], gold["players"], gold["withheld"]) == ("Gold", 6, 6, 0)
    rows = gold["rows"]
    assert [r["rank"] for r in rows] == [1, 2, 3, 4, 5, 6]
    assert [r["maps"] for r in rows] == [5] * 6
    assert [r["percentile"] for r in rows] == [91.7, 75.0, 58.3, 41.7, 25.0, 8.3]
    # only the top groups are named
    assert [r["label"] for r in rows] == ["top_10", "top_25", None, None, None, None]


def test_the_rating_is_the_season_leaderboards_own():
    reports = [report("Gold")] * 5
    shaped = [{"shadow_explorations": {"ktpr_v2": {"players": [
        {"player_id": n, "team": t, "rating": (r - 100.0) / 15.0} for n, t, r in TEAMS]}}}] * 5
    board = {p["player_id"]: round(100.0 + 15.0 * p["rating"], 2)
             for p in build_ktpr_v22(shaped)["players"]}
    doc = document(reports)
    assert {r["name"]: r["rating"] for r in doc["divisions"][0]["rows"]} == board
    assert doc["method_version"] == build_ktpr_v22(shaped)["method_version"]


def test_a_placement_needs_five_maps_in_that_division():
    # A1 plays three Gold maps and two Silver: five in the season, placed in neither.
    others = TEAMS[1:]
    reports = ([report("Gold")] * 3 + [report("Gold", others)] * 2
               + [report("Silver", (("A1", 1, 130.0), ("S1", 2, 90.0)))] * 2)
    doc = document(reports)
    gold, silver = doc["divisions"]
    assert "A1" not in [r["name"] for r in gold["rows"]]
    assert (gold["played"], gold["players"], gold["withheld"]) == (6, 5, 1)
    assert (silver["played"], silver["players"], silver["rows"]) == (2, 0, [])
    assert doc["placed_players"] == 5 and doc["rated_players"] == 7


def test_tied_players_share_a_percentile():
    tied = (("A1", 1, 120.0), ("A2", 1, 120.0), ("B1", 2, 80.0), ("B2", 2, 80.0))
    rows = document([report("Gold", tied)] * 5)["divisions"][0]["rows"]
    assert [(r["rank"], r["percentile"]) for r in rows] == [(1, 75.0), (1, 75.0), (3, 25.0), (3, 25.0)]


def test_a_report_without_a_rating_block_is_skipped():
    doc = document([report("Gold")] * 5 + [{"division": "Gold", "ktpr": {"status": "unavailable"}},
                                           {"division": None, "ktpr": report("Gold")["ktpr"]}])
    assert doc["source_report_count"] == 5


def test_the_recent_average_is_the_last_five_maps_by_start_time():
    # A1 rates 100 on the first two days and 130 on the last five. The reports
    # arrive newest first, so list order would average the wrong five.
    def day(n):
        a1 = 130.0 if n > 2 else 100.0
        return report("Gold", (("A1", 1, a1),) + TEAMS[1:], started_at=f"2026-10-{n:02d}T19:00:00+00:00")
    doc = document([day(n) for n in range(7, 0, -1)])
    rows = {r["name"]: r for r in doc["divisions"][0]["rows"]}
    assert rows["A1"]["recent_rating"] == 130.0
    assert rows["B3"]["recent_rating"] == 70.0
    # Only A1 varies: 1285.71 over 36 degrees of freedom, for a five-map mean.
    assert (doc["recent_maps"], doc["recent_margin"]) == (5, 2.67)
    assert KB.validate_for_import(doc) == []


def test_without_a_start_time_on_every_map_the_recent_average_is_withheld():
    dated = [report("Gold", started_at=f"2026-10-0{n}T19:00:00+00:00") for n in range(1, 6)]
    doc = document(dated + [report("Gold")])
    assert doc["recent_margin"] is None
    assert {r["recent_rating"] for r in doc["divisions"][0]["rows"]} == {None}
    assert KB.validate_for_import(doc) == []


def test_the_import_guard_accepts_what_the_builder_writes():
    assert KB.validate_for_import(document()) == []


@pytest.mark.parametrize("damage", [
    lambda d: d.update(kind="mmr_openskill"),
    lambda d: d.update(players=[{"name": "a"}]),
    lambda d: d["divisions"][0]["rows"][0].update(player_id=7),
    lambda d: d["divisions"][0]["rows"][0].update(steam_id64="76561198000000000"),
    lambda d: d["divisions"][0]["rows"][0].update(rating="130"),
    lambda d: d["divisions"][0]["rows"][0].update(label="bottom_10"),
    lambda d: d["divisions"][0]["rows"][0].update(recent_rating="118"),
    lambda d: d["divisions"][0]["rows"][0].update(trend="down"),
    lambda d: d.update(recent_margin="4.75"),
    lambda d: d["divisions"][0]["rows"][0].update(name=""),
    lambda d: d["divisions"][0].update(players=99),
    lambda d: d.update(divisions=[]),
    lambda d: d.update(season_number="10"),
])
def test_the_import_guard_refuses_anything_else(damage):
    doc = document()
    damage(doc)
    assert KB.validate_for_import(doc)


def test_the_import_guard_refuses_a_non_object():
    assert KB.validate_for_import(None)


def test_import_mmr_inserts_a_bands_document(tmp_path):
    path = tmp_path / "ktpr_division_bands_payload.json"
    path.write_text(json.dumps(document()), encoding="utf-8")
    queries = []

    class Db:
        def sql(self, query):
            queries.append(query)
            return "payload_sha256\trevision\n" if query.startswith("SELECT") else ""

    with mock.patch.object(report_service, "LocalMysql", Db):
        rc = report_service.cmd_import_mmr(
            argparse.Namespace(repo=str(ROOT), payload=str(path)))
    assert rc == 0
    inserts = [q for q in queries if q.startswith("INSERT")]
    assert len(inserts) == 1
    assert f"VALUES ({report_service.sql_str(KB.AGGREGATE_KIND)}, 1," in inserts[0]


def test_import_mmr_refuses_a_bands_document_with_an_id(tmp_path):
    doc = document()
    doc["divisions"][0]["rows"][0]["player_id"] = 7
    path = tmp_path / "p.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with mock.patch.object(report_service, "LocalMysql",
                           mock.Mock(side_effect=AssertionError("must not connect"))):
        assert report_service.cmd_import_mmr(
            argparse.Namespace(repo=str(ROOT), payload=str(path))) == 1


def test_weekly_job_hands_the_rating_block_to_the_builder(monkeypatch):
    pytest.importorskip("openskill")
    import run_weekly as RW

    def fake_fetch(key, table, select, extra="", *, order):
        if table == "match_game_link":
            return [{"match": {"season_id": 2, "division": {"name": "Gold"}},
                     "game": {"game_match_id": f"g{i}"}} for i in range(5)]
        assert "ktpr:payload->ratings->ktpr_v2" in select and "started_at" in select
        return [{"match_id": f"g{i}", "report_schema_version": 46, "revision": 1,
                 "started_at": f"2026-10-0{i + 1}T19:00:00+00:00",
                 "players": [], "classes": [], "ktpr": report("Gold")["ktpr"]} for i in range(5)]

    monkeypatch.setattr(RW, "fetch", fake_fetch)
    reports, schema = RW.division_reports("k", {"id": 2, "number": 10})
    doc = KB.build_by_division(reports, season_number=10, report_schema_version=schema)
    assert schema == 46 and doc["placed_players"] == 6
    assert doc["divisions"][0]["rows"][0]["recent_rating"] == 130.0
    assert KB.validate_for_import(doc) == []
