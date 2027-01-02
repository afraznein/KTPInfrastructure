"""A replayed half's report must not count the attempt it replaced.

The daemon moves a half's start_time when it is replayed on another map and
keeps the first attempt's rows under the same match id and half. The report of
such a match has to equal the report of the same match played once.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from scripts import match_analytics as analytics
from scripts.abandoned_attempt import EVENT_CLOCKS
from tests.e2e_stats.ephemeral_mysql import EphemeralMysql

FIXTURE = Path(__file__).resolve().parent / "fixtures/analytics-phase-a-contract.sql"
MATCH = "phase-a-contract-TEST"
STARTS = {1: "2026-08-16 20:00:00", 2: "2026-08-16 20:11:00"}
# The stock tables this fixture builds without the clock production has.
CLOCKLESS = ("hlstats_Events_Teamkills", "hlstats_Events_Suicides",
             "hlstats_Events_Statsme", "hlstats_Events_Statsme2")
GHOST = 99
EXPORT = Path(__file__).resolve().parents[2] / "scripts" / "ktp-stats-export.py"


def _prepare(db: EphemeralMysql) -> None:
    analytics.load_fixture(db, FIXTURE)
    db.sql("ALTER TABLE ktp_matches ADD created_at timestamp NULL;"
           "UPDATE ktp_matches SET created_at = start_time;")
    for table in CLOCKLESS:
        half_two = ("half = 2" if table != "hlstats_Events_Statsme2" else "playerId > 6")
        db.sql(f"ALTER TABLE {table} ADD eventTime datetime;"
               f"UPDATE {table} SET eventTime = IF({half_two}, "
               "'2026-08-16 20:20:00', '2026-08-16 20:09:00');")


def _play_it_earlier_too(db: EphemeralMysql, half: int, minutes: int) -> list[str]:
    """Copy one half's rows to an earlier attempt, and add a player who left."""
    start = STARTS[half]
    end = "2026-08-16 20:10:30" if half == 1 else "2026-08-16 20:21:30"
    copied = []
    for table, clock in EVENT_CLOCKS.items():
        columns = [row["name"] for row in analytics.tsv_rows(db.sql(
            "SELECT column_name AS name FROM information_schema.columns "
            f"WHERE table_schema = DATABASE() AND table_name = '{table}' "
            "AND column_name <> 'id'"))]
        if not columns:
            continue
        shifted = [
            f"{name} - INTERVAL {minutes} MINUTE" if name == clock
            else f"{name} - {minutes * 60}" if name == "event_epoch" else name
            for name in columns]
        before = db.sql(f"SELECT COUNT(*) FROM {table}")
        db.sql(f"INSERT INTO {table} ({', '.join(columns)}) "
               f"SELECT {', '.join(shifted)} FROM {table} WHERE match_id = '{MATCH}' "
               f"AND {clock} BETWEEN '{start}' AND '{end}'")
        if db.sql(f"SELECT COUNT(*) FROM {table}") != before:
            copied.append(table)
    db.sql(f"""
INSERT INTO ktp_match_players VALUES ('{MATCH}',{GHOST},'BOT:0099','Left early',1,
  '{start}' - INTERVAL {minutes - 1} MINUTE);
INSERT INTO hlstats_Events_Frags (match_id,half,killerId,victimId,weapon,headshot,eventTime)
  VALUES ('{MATCH}',{half},{GHOST},7,'garand',0,'{start}' - INTERVAL {minutes - 1} MINUTE);
""")
    return copied


def _mark_replayed(db: EphemeralMysql, half: int, minutes: int) -> None:
    db.sql(f"UPDATE ktp_matches SET created_at = start_time - INTERVAL {minutes} MINUTE "
           f"WHERE half = {half}")


def _report(db: EphemeralMysql) -> dict:
    report = analytics.build_report(db, MATCH, FIXTURE)
    report.pop("generated_at")
    return report


def _differences(a, b, path="") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for key in sorted(set(a) | set(b), key=str)
                for d in _differences(a.get(key), b.get(key), f"{path}.{key}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b))
                for d in _differences(x, y, f"{path}[{i}]")]
    return [] if a == b else [path]


@pytest.mark.parametrize("half,minutes", [(1, 30), (2, 30)])
def test_a_replayed_half_reports_as_if_it_was_played_once(tmp_path, half, minutes):
    with EphemeralMysql.start(parent=tmp_path) as db:
        _prepare(db)
        once = _report(db)
        copied = _play_it_earlier_too(db, half, minutes)
        assert {"hlstats_Events_Frags", "hlstats_Events_Statsme",
                "ktp_damage_events", "ktp_position_samples", "ktp_life_events",
                "ktp_flag_captures"} <= set(copied)
        # The control: unmarked, the same rows are counted, so this fixture
        # would notice a query that reads them.
        counted = _report(db)
        kills = [sum(p["kills"] for p in r["players"]) for r in (once, counted)]
        assert kills[1] == kills[0] + 7
        for block in ("players", "player_halves", "weapons", "assists", "duel_matrix"):
            assert counted[block] != once[block], block
        _mark_replayed(db, half, minutes)
        assert _differences(once, _report(db)) == []


def test_ingest_totals_that_count_both_attempts_warn_and_do_not_withhold(tmp_path):
    with EphemeralMysql.start(parent=tmp_path) as db:
        _prepare(db)
        _play_it_earlier_too(db, 1, 30)
        db.sql("UPDATE ktp_match_stats SET kills = kills + 1, damage = damage + 50 "
               "WHERE player_id = 1")

        def levels():
            return {c["code"]: c["level"] for c in _report(db)["quality"]["checks"]}

        before = levels()
        assert before["aggregate_reconciliation"] == "FAIL"
        _mark_replayed(db, 1, 30)
        after = levels()
        assert after["aggregate_reconciliation"] == "WARN"
        assert after["damage_reconciliation"] == "WARN"


def test_a_replaced_manifest_is_dated_by_its_own_start(tmp_path):
    with EphemeralMysql.start(parent=tmp_path) as db:
        _prepare(db)
        columns = {row["name"] for row in analytics.tsv_rows(db.sql(
            "SELECT column_name AS name FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = 'ktp_capture_manifests'"))}
        if not columns:
            db.sql("""
CREATE TABLE ktp_capture_manifests (id int AUTO_INCREMENT PRIMARY KEY, server_id int,
  match_id varchar(64), half int, map_name varchar(32), producer varchar(32),
  producer_version varchar(32), schema_version int, capabilities varchar(255),
  position_interval decimal(5,2), map_revision_algorithm varchar(16),
  map_revision_sha256 char(64), event_epoch bigint unsigned, event_time datetime,
  created_at timestamp NULL) COLLATE utf8mb4_unicode_ci;
CREATE TABLE ktp_capture_health (match_id varchar(64), half int, event_type varchar(32),
  attempted int, enqueued int, dropped int, emitted int, daemon_received int,
  daemon_accepted int, daemon_rejected int, correlation_failure_count int,
  sequence_gap_count int, duplicate_or_reordered_count int)
  COLLATE utf8mb4_unicode_ci;""")
        for half, start in STARTS.items():
            received = (f"'{start}' - INTERVAL 30 MINUTE" if half == 1 else f"'{start}'")
            db.sql(f"""
INSERT INTO ktp_capture_manifests (server_id, match_id, half, schema_version, capabilities,
  position_interval, event_epoch, event_time, created_at)
VALUES (2, '{MATCH}', {half}, 26, 'objective_attempt,grenade_entity', 2.0,
  UNIX_TIMESTAMP('{start}'), '{start}', {received});""")
        _mark_replayed(db, 1, 30)

        def latency_errors(handle):
            found = analytics.match_capture_authorization(
                handle, MATCH, capture_tables_available=True)
            return [e for e in found["match_errors"] if "latency" in e]

        assert latency_errors(db), "the stored row is dated by the abandoned attempt"
        assert latency_errors(analytics.without_abandoned_attempts(db, MATCH)) == []


def test_the_exported_box_score_leaves_the_attempt_out(tmp_path):
    spec = importlib.util.spec_from_file_location("_ktp_stats_export_e2e", EXPORT)
    export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export)

    with EphemeralMysql.start(parent=tmp_path) as db:
        export.DB_NAME = db.database

        class Db:
            def json_rows(self, sql):
                body = db.sql(sql).split("\n", 1)[1].strip()
                return [] if body == "NULL" else json.loads(body)

        def totals():
            return export.fetch_scoreboard_totals(
                export.without_abandoned_attempts(Db(), MATCH), MATCH)

        _prepare(db)
        once = totals()
        _play_it_earlier_too(db, 1, 30)
        assert totals() != once
        _mark_replayed(db, 1, 30)
        assert totals() == once
