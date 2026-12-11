"""aggregate skips a tick whose inputs match the last run's, without changing
what it writes.

Every report body is ~2 MB and aggregate ran over all of them every 15 minutes,
so the marker is what keeps the season aggregate off the buffer pool. These
tests pin both halves: an unchanged tick reads no body and writes nothing, and
any input that can change the payload (a new or superseded report, the floor,
the code) forces a full run whose payloads equal the old single-query path's.
"""
import argparse
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import report_service
from scripts.report_service import (
    aggregate_marker, aggregator_code_digest, build_aggregates, fetch_reports,
    latest_publishable_ids, latest_publishable_reports, marker_path)
from tests.unit.test_report_service import AggregatesSynthetic

FLOOR = "2026-09-13"
IN_SEASON = "2026-09-14 21:00:00"


def report(match_id, mapname, kills=10):
    r = AggregatesSynthetic._report(None, mapname, [
        {"cross_team": True, "killer_id": 1, "victim_id": 2, "kills": kills,
         "killer_name": "a", "victim_name": "b"}])
    r["match_id"] = match_id
    return r


class ReportsDb:
    """Answers the queries aggregate sends, from an in-memory report table.

    rows: (id, match_id, official_start, body). The latest id per match wins,
    as the real JOIN does; rows are returned in match_id order."""

    def __init__(self, rows):
        self.rows = list(rows)
        self.queries = []
        self.inserts = []
        self.stored = {}          # kind -> (sha, revision)
        self.fail_insert = False

    def latest(self):
        best = {}
        for rid, mid, official, body in self.rows:
            if mid not in best or rid > best[mid][0]:
                best[mid] = (rid, mid, official, body)
        return [best[m] for m in sorted(best)]

    def sql(self, query):
        self.queries.append(query)
        if "JOIN (SELECT match_id, MAX(id)" in query:
            col = "id" if ", r.id FROM" in query else "report"
            lines = [f"match_start\tofficial_start\t{col}"]
            for rid, _mid, official, body in self.latest():
                value = str(rid) if col == "id" else json.dumps(body)
                lines.append(f"{official}\t{official}\t{value}")
            return "\n".join(lines) + "\n"
        m = re.match(r"SELECT id, report FROM ktp_match_reports WHERE id IN "
                     r"\(([\d, ]+)\)", query)
        if m:
            wanted = {int(x) for x in m.group(1).split(",")}
            # Deliberately not in the caller's order.
            hits = sorted((r for r in self.rows if r[0] in wanted),
                          key=lambda r: -r[0])
            return "id\treport\n" + "".join(
                f"{rid}\t{json.dumps(body)}\n" for rid, _, _, body in hits)
        if query.startswith("SELECT payload_sha256"):
            kind = re.search(r"UNHEX\('([0-9a-f]+)'\)", query).group(1)
            kind = bytes.fromhex(kind).decode("utf-8")
            if kind not in self.stored:
                return ""
            sha, rev = self.stored[kind]
            return f"payload_sha256\trevision\n{sha}\t{rev}\n"
        if query.startswith("INSERT INTO ktp_web_season_aggregates"):
            if self.fail_insert:
                raise RuntimeError("mysql failed rc=1")
            hexes = re.findall(r"UNHEX\('([0-9a-f]+)'\)", query)
            kind, _gen, sha, body = (bytes.fromhex(h).decode("utf-8")
                                     for h in hexes)
            rev = self.stored.get(kind, ("", 0))[1] + 1
            self.stored[kind] = (sha, rev)
            self.inserts.append((kind, json.loads(body)))
            return ""
        raise AssertionError(f"unexpected query: {query[:120]}")

    def body_reads(self):
        return sum(1 for q in self.queries
                   if "r.report" in q or q.startswith("SELECT id, report"))


class MarkerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = ReportsDb([
            (1, "m1", IN_SEASON, report("m1", "dod_anzio")),
            (2, "m2", IN_SEASON, report("m2", "dod_avalanche", kills=30)),
            (3, "m3", IN_SEASON, report("m3", "dod_anzio", kills=25)),
            (4, "pre", "2026-09-01 20:00:00", report("pre", "dod_flash")),
            # Ties dod_avalanche on match count, so the map order in the
            # payload depends on the order the reports arrive in.
            (5, "m5", IN_SEASON, report("m5", "dod_flash", kills=7)),
        ])
        patcher = mock.patch.object(report_service, "LocalMysql",
                                    lambda: self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_aggregate(self, since=FLOOR, state_dir="default", force=False):
        if state_dir == "default":
            state_dir = self.tmp.name
        args = argparse.Namespace(since=since, state_dir=state_dir,
                                  force=force)
        before = (len(self.db.queries), len(self.db.inserts),
                  self.db.body_reads())
        rc = report_service.cmd_aggregate(args)
        self.assertEqual(rc, 0)
        return (len(self.db.inserts) - before[1],
                self.db.body_reads() - before[2])


class UnchangedInputsSkip(MarkerTestCase):
    def test_first_run_is_full_and_records_a_marker(self):
        inserts, reads = self.run_aggregate()
        self.assertEqual(inserts, 5)
        self.assertGreater(reads, 0)
        self.assertTrue((Path(self.tmp.name) / "aggregate.marker").is_file())

    def test_second_run_reads_no_body_and_writes_nothing(self):
        self.run_aggregate()
        inserts, reads = self.run_aggregate()
        self.assertEqual((inserts, reads), (0, 0))

    def test_a_new_report_forces_a_full_run(self):
        self.run_aggregate()
        self.db.rows.append((7, "m4", IN_SEASON,
                             report("m4", "dod_avalanche", kills=50)))
        inserts, reads = self.run_aggregate()
        self.assertGreater(reads, 0)
        self.assertGreater(inserts, 0)

    def test_a_regenerated_report_forces_a_full_run(self):
        # Same match, new revision: the latest id moves, the match set does not.
        self.run_aggregate()
        self.db.rows.append((6, "m2", IN_SEASON,
                             report("m2", "dod_avalanche", kills=31)))
        _, reads = self.run_aggregate()
        self.assertGreater(reads, 0)

    def test_a_match_leaving_scope_forces_a_full_run(self):
        self.run_aggregate()
        self.db.rows = [r for r in self.db.rows if r[1] != "m3"]
        _, reads = self.run_aggregate()
        self.assertGreater(reads, 0)

    def test_a_different_floor_forces_a_full_run(self):
        self.run_aggregate()
        _, reads = self.run_aggregate(since="2026-09-14")
        self.assertGreater(reads, 0)

    def test_a_code_change_forces_a_full_run(self):
        self.run_aggregate()
        with mock.patch.object(report_service, "aggregator_code_digest",
                               lambda: "0" * 64):
            _, reads = self.run_aggregate()
        self.assertGreater(reads, 0)

    def test_force_runs_in_full(self):
        self.run_aggregate()
        _, reads = self.run_aggregate(force=True)
        self.assertGreater(reads, 0)

    def test_no_state_dir_runs_in_full_every_time(self):
        self.run_aggregate(state_dir=None)
        _, reads = self.run_aggregate(state_dir=None)
        self.assertGreater(reads, 0)
        self.assertFalse((Path(self.tmp.name) / "aggregate.marker").exists())

    def test_a_failed_run_records_no_marker(self):
        self.db.fail_insert = True
        with self.assertRaises(RuntimeError):
            self.run_aggregate()
        self.assertFalse((Path(self.tmp.name) / "aggregate.marker").exists())
        self.db.fail_insert = False
        inserts, _ = self.run_aggregate()
        self.assertEqual(inserts, 5)

    def test_an_unwritable_marker_costs_a_full_run_not_a_failure(self):
        missing = str(Path(self.tmp.name) / "no" / "such" / "dir")
        self.run_aggregate(state_dir=missing)
        _, reads = self.run_aggregate(state_dir=missing)
        self.assertGreater(reads, 0)

    def test_a_corrupt_marker_runs_in_full(self):
        self.run_aggregate()
        (Path(self.tmp.name) / "aggregate.marker").write_bytes(b"\xff\xfe")
        _, reads = self.run_aggregate()
        self.assertGreater(reads, 0)


class OutputUnchanged(MarkerTestCase):
    def test_payloads_equal_the_single_query_path(self):
        expected = build_aggregates(latest_publishable_reports(self.db, FLOOR))
        self.run_aggregate()
        self.assertEqual(dict(self.db.inserts), expected)

    def test_the_cheap_query_reads_ids_not_bodies(self):
        latest_publishable_ids(self.db, FLOOR)
        self.assertNotIn("r.report", self.db.queries[-1])
        self.assertIn("m.match_type IN (0, 4)", self.db.queries[-1])

    def test_ids_hold_back_what_the_body_query_holds_back(self):
        ids = latest_publishable_ids(self.db, FLOOR)
        bodies = latest_publishable_reports(self.db, FLOOR)
        self.assertEqual(ids, [1, 2, 3, 5])
        self.assertEqual([b["match_id"] for b in bodies], ["m1", "m2", "m3", "m5"])

    def test_fetch_keeps_the_callers_order_across_chunks(self):
        with mock.patch.object(report_service, "FETCH_CHUNK", 2):
            got = fetch_reports(self.db, [3, 1, 2])
        self.assertEqual([r["match_id"] for r in got], ["m3", "m1", "m2"])
        self.assertEqual(sum(q.startswith("SELECT id, report")
                             for q in self.db.queries), 2)

    def test_fetch_refuses_a_vanished_report(self):
        with self.assertRaises(RuntimeError):
            fetch_reports(self.db, [1, 99])


class MarkerShape(unittest.TestCase):
    def test_order_and_every_input_count(self):
        base = aggregate_marker([1, 2], FLOOR, "c")
        self.assertEqual(base, aggregate_marker([1, 2], FLOOR, "c"))
        for other in (aggregate_marker([2, 1], FLOOR, "c"),
                      aggregate_marker([1, 2, 3], FLOOR, "c"),
                      aggregate_marker([12], FLOOR, "c"),
                      aggregate_marker([1, 2], "2026-09-14", "c"),
                      aggregate_marker([1, 2], FLOOR, "d")):
            self.assertNotEqual(base, other)

    def test_code_digest_follows_any_scripts_module(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.py").write_bytes(b"x = 1\n")
            first = aggregator_code_digest(root)
            (root / "b.py").write_bytes(b"")
            second = aggregator_code_digest(root)
            (root / "a.py").write_bytes(b"x = 2\n")
            third = aggregator_code_digest(root)
        self.assertEqual(len({first, second, third}), 3)

    def test_state_directory_takes_the_first_systemd_entry(self):
        self.assertEqual(marker_path("/var/lib/a:/var/lib/b"),
                         Path("/var/lib/a") / "aggregate.marker")
        self.assertIsNone(marker_path(None))
        self.assertIsNone(marker_path(""))

    def test_cli_reads_state_directory_and_force(self):
        seen = []
        with mock.patch.dict("os.environ", {"STATE_DIRECTORY": "/s"}), \
                mock.patch.object(report_service, "cmd_aggregate",
                                  lambda a: seen.append(a) or 0):
            # The default is read when the parser is built, inside main().
            report_service.main(["--repo", ".", "aggregate", "--since", FLOOR,
                                 "--force"])
        self.assertEqual((seen[0].state_dir, seen[0].force), ("/s", True))


def test_the_unit_gives_aggregate_a_state_directory():
    unit = (Path(__file__).resolve().parents[2]
            / "systemd" / "ktp-reports.service").read_text(encoding="utf-8")
    assert re.search(r"^StateDirectory=ktp-reports$", unit, re.M)


if __name__ == "__main__":
    unittest.main()
