"""Per-division stat baselines: the weekly job's builder, the import guard,
and the import command's routing. Offline; no host, no network."""
import argparse
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "mmr"))

from scripts import report_service, stat_baselines as SB  # noqa: E402


def published(division, players, lives):
    """players: (name, observed_seconds, kills_per_minute); lives: (name, class_code, lives)."""
    return {"division": division,
            "players": [{"name": n, "observed_seconds": s, "kills_per_minute": k,
                         "deaths": 10} for n, s, k in players],
            "player_classes": {"rows": [{"name": n, "class_code": c, "lives": x}
                                        for n, c, x in lives]}}


def document():
    return SB.build_by_division([
        published("Gold", [("a", 600, 2.0), ("b", 600, 1.0), ("c", 100, 9.0)],
                  [("a", "garand", 5), ("b", "spring", 5)]),
        published("Gold", [("a", 600, 3.0)], [("a", "garand", 2)]),
        published("Silver", [("d", 600, 1.0)], [("d", "garand", 4)]),
        published(None, [("e", 600, 5.0)], []),
    ], season_number=10, report_schema_version=46)


def test_groups_by_division_and_by_class_within_it():
    doc = document()
    assert doc["player_maps"] == 4            # the short stint and the unlinked game are out
    assert doc["source_report_count"] == 3
    gold, silver = doc["divisions"]
    assert (gold["division"], gold["matches"], gold["player_maps"]) == ("Gold", 2, 3)
    assert gold["stats"]["kills_per_minute"]["mean"] == 2.0
    assert silver["stats"]["kills_per_minute"]["n"] == 1
    cells = {(c["division"], c["class_code"]): c["player_maps"]
             for c in doc["class_divisions"]}
    assert cells == {("Gold", "garand"): 2, ("Gold", "spring"): 1, ("Silver", "garand"): 1}
    assert all(row["low_sample"] for row in doc["divisions"] + doc["class_divisions"])


def test_the_builders_own_output_passes_the_import_guard():
    assert SB.validate_for_import(document()) == []


@pytest.mark.parametrize("damage", [
    lambda d: d.update(kind="stat_baselines"),
    lambda d: d.update(players=[{"name": "a"}]),
    lambda d: d["divisions"][0].update(name="a"),
    lambda d: d["class_divisions"][0]["stats"]["raw_accuracy"].update(mean="a"),
    lambda d: d.update(divisions=[]),
    lambda d: d.update(season_number="10"),
])
def test_the_import_guard_refuses_anything_else(damage):
    doc = document()
    damage(doc)
    assert SB.validate_for_import(doc)


def test_carries_no_player_names():
    body = json.dumps(document())
    assert '"name"' not in body and '"a"' not in body


def test_import_mmr_inserts_a_division_document(tmp_path):
    path = tmp_path / "stat_baselines_division_payload.json"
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
    assert f"VALUES ({report_service.sql_str(SB.DIVISION_KIND)}, 1," in inserts[0]


def test_import_mmr_refuses_a_division_document_with_a_name(tmp_path):
    doc = document()
    doc["divisions"][0]["name"] = "a"
    path = tmp_path / "p.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with mock.patch.object(report_service, "LocalMysql",
                           mock.Mock(side_effect=AssertionError("must not connect"))):
        assert report_service.cmd_import_mmr(
            argparse.Namespace(repo=str(ROOT), payload=str(path))) == 1


def test_weekly_job_takes_the_season_and_the_newest_revision(monkeypatch):
    pytest.importorskip("openskill")
    import run_weekly as RW

    def row(player, kpm):
        return [{"name": player, "observed_seconds": 600, "kills_per_minute": kpm}]

    def fake_fetch(key, table, select, extra="", *, order):
        if table == "match_game_link":
            return [
                {"match": {"season_id": 2, "division": {"name": "Gold"}},
                 "game": {"game_match_id": "g1"}},
                {"match": {"season_id": 9, "division": {"name": "Gold"}},
                 "game": {"game_match_id": "old"}},
                {"match": {"season_id": 2, "division": None},
                 "game": {"game_match_id": "nodiv"}},
            ]
        assert table == "match_report" and '"old"' not in extra and '"nodiv"' not in extra
        # ordered as the fetch asks: schema, then revision; the last row wins
        return [{"match_id": "g1", "report_schema_version": 45, "revision": 3,
                 "players": row("a", 9.0), "classes": []},
                {"match_id": "g1", "report_schema_version": 46, "revision": 1,
                 "players": row("a", 2.0), "classes": []}]

    monkeypatch.setattr(RW, "fetch", fake_fetch)
    reports, schema = RW.division_reports("k", {"id": 2, "number": 10})
    doc = SB.build_by_division(reports, season_number=10, report_schema_version=schema)
    assert doc["season_number"] == 10 and doc["report_schema_version"] == 46
    assert doc["player_maps"] == 1
    assert doc["divisions"][0]["stats"]["kills_per_minute"]["mean"] == 2.0
    assert SB.validate_for_import(doc) == []


def test_rates_stored_as_text_are_read_as_numbers():
    report = {"match": {"map_name": "dod_anzio"},
              "players": [{"player_id": i, "observed_seconds": 600, "deaths": 10,
                           "kills_per_minute": k, "points_per_minute": None}
                          for i, k in enumerate(("0.500", "1.500"))]}
    stats = SB.build([report, report])["maps"][0]["stats"]
    assert (stats["kills_per_minute"]["n"], stats["kills_per_minute"]["mean"]) == (4, 1.0)
    assert stats["points_per_minute"]["n"] == 0
