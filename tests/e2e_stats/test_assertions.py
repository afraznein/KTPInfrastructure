"""Unit tests for the Lane B database assertions.

These test the *judgements*, not the database. Whether MySQL returns the right
rows is Lane B's job; whether a row count of zero produces a failure with a
message someone can act on at 06:00 is this file's job.

The bar for each assertion is: would it catch the specific failure it was
written for, and does it stay quiet on a legitimate run? Both directions are
tested, because an assertion that never fires is the same as no assertion.
"""

from __future__ import annotations

import re
import sqlite3

import pytest

from . import assertions
from scripts import match_analytics as analytics


class FakeDb:
    """Answers queries from canned numbers, matched on query substrings."""

    database = "hlstatsx_test"

    def __init__(self, *, ppa=0, pa=0, frags=0, players=0, positions=None):
        self._ppa, self._pa = ppa, pa
        self._frags, self._players = frags, players
        # (rows, nulls, all_zero, distinct, max_abs)
        self._positions = positions

    def sql(self, query):
        if "COUNT(DISTINCT" in query:
            if self._positions is None:
                return "a\tb\tc\td\te\n"
            return ("total\tnulls\tzeros\tdistinct\tmax\n"
                    + "\t".join(str(v) for v in self._positions) + "\n")
        return ""

    def count(self, query):
        if "PlayerPlayerActions" in query:
            return self._ppa
        if "PlayerActions" in query:
            return self._pa
        if "Events_Frags" in query:
            return self._frags
        if "hlstats_Players" in query:
            return self._players
        return 0

    def scalar(self, query):
        return None


_PPA = "hlstats_Events_PlayerPlayerActions"
_PA = "hlstats_Events_PlayerActions"


class FlagStateDb(FakeDb):
    def __init__(self, *, rows, initial, bad_owners=0):
        super().__init__()
        self.rows = rows
        self.initial = initial
        self.bad_owners = bad_owners

    def count(self, query):
        if "ktp_flag_state_events" not in query:
            return super().count(query)
        if "owner_team NOT IN" in query:
            return self.bad_owners
        if "is_initial = 1" in query:
            return self.initial
        return self.rows


class QueryCaptureDb(FakeDb):
    def __init__(self, rows):
        super().__init__()
        self.rows = rows
        self.queries = []

    def count(self, query):
        self.queries.append(query)
        return self.rows


class CadenceDb(FakeDb):
    def __init__(self, ticks):
        super().__init__()
        self.ticks = ticks
        self.query = ""

    def sql(self, query):
        self.query = query
        return "game_time\n" + "\n".join(str(value) for value in self.ticks) + "\n"


class TelemetryDb(FakeDb):
    def __init__(self, *, objective=None, grenade=None, witness_rows=None,
                 objective_witness_rows=None):
        super().__init__()
        self.objective = objective or {}
        self.grenade = grenade or {}
        self.witness_rows = witness_rows or []
        self.objective_witness_rows = objective_witness_rows or []
        self.queries = []

    def count(self, query):
        self.queries.append(query)
        if "ktp_capture_health" in query:
            if "event_type='objective_attempt'" in query:
                return self.objective.get("health_accepted", self.objective.get("rows", 0))
            if "event_type='grenade_entity'" in query:
                return self.grenade.get("health_accepted", self.grenade.get("rows", 0))
        if "ktp_objective_attempt_events" in query:
            if ") duplicates" in query:
                return self.objective.get("duplicate_terminals", 0)
            if "JOIN ktp_objective_attempt_events terminals" in query:
                return self.objective.get("invalid_sequence_order", 0)
            if "event_kind NOT IN" in query:
                return self.objective.get("invalid", 0)
            attempt = re.search(r"attempt_id=(\d+)", query)
            if attempt:
                rows = [
                    row for row in self.objective_witness_rows
                    if row["attempt_id"] == int(attempt.group(1))
                ]
                kind = re.search(r"event_kind='([^']+)'", query)
                sequence = re.search(r"producer_sequence=(\d+)", query)
                reason = re.search(r"stop_reason='([^']+)'", query)
                if kind:
                    rows = [row for row in rows if row["event_kind"] == kind.group(1)]
                if sequence:
                    rows = [
                        row for row in rows
                        if row["producer_sequence"] == int(sequence.group(1))
                    ]
                if "stop_reason IS NULL" in query:
                    rows = [row for row in rows if row["stop_reason"] is None]
                elif reason:
                    rows = [row for row in rows if row["stop_reason"] == reason.group(1)]
                return len(rows)
            if "event_kind='start'" in query:
                return self.objective.get("starts", 0)
            if "event_kind='complete'" in query:
                return self.objective.get("completes", 0)
            if "event_kind='stop'" in query:
                return self.objective.get("stops", 0)
            return self.objective.get("rows", 0)
        if "ktp_grenade_entity_events" in query:
            if ") grenade_entities" in query:
                return self.grenade.get("entities", 0)
            if ") incomplete_entities" in query:
                return self.grenade.get("incomplete", 0)
            if "entity_kind NOT IN" in query:
                return self.grenade.get("invalid", 0)
            if "weapon_id IN (29,30,31,40)" in query:
                return self.grenade.get("forbidden", 0)
            key = re.search(r"entindex=(\d+) AND serial=(\d+)", query)
            if key:
                rows = [
                    row for row in self.witness_rows
                    if row["entindex"] == int(key.group(1))
                    and row["serial"] == int(key.group(2))
                ]
                weapon_id = re.search(r"weapon_id=(\d+)", query)
                weapon_type = re.search(r"weapon_type='([^']+)'", query)
                exact_kind = re.search(r"entity_kind='([^']+)'", query)
                allowed_kinds = re.search(r"entity_kind IN \(([^)]+)\)", query)
                if weapon_id:
                    rows = [row for row in rows if row["weapon_id"] == int(weapon_id.group(1))]
                if weapon_type:
                    rows = [row for row in rows if row["weapon_type"] == weapon_type.group(1)]
                if exact_kind:
                    rows = [row for row in rows if row["entity_kind"] == exact_kind.group(1)]
                elif allowed_kinds:
                    kinds = {value.strip(" '") for value in allowed_kinds.group(1).split(",")}
                    rows = [row for row in rows if row["entity_kind"] in kinds]
                return len(rows)
            return self.grenade.get("rows", 0)
        return super().count(query)


class LifeEventDb(FakeDb):
    def __init__(self, *, rows, starts, deaths, invalid=0, duplicates=0,
                 stamped=0, live=0):
        super().__init__()
        self.rows = rows
        self.starts = starts
        self.deaths = deaths
        self.invalid = invalid
        self.duplicates = duplicates
        self.stamped = stamped
        self.live = live

    def count(self, query):
        if "ktp_life_events" not in query:
            return super().count(query)
        if "round_live IS NOT NULL" in query:
            return self.stamped
        if "round_live = 1" in query:
            return self.live
        if "duplicates" in query:
            return self.duplicates
        if "boundary_kind = 'start'" in query and "NOT IN" not in query:
            return self.starts
        if "boundary_kind = 'end'" in query and "reason = 'death'" in query:
            return self.deaths
        if "NOT IN ('start','end')" in query:
            return self.invalid
        return self.rows


class CaptureSchemaDb(FakeDb):
    def __init__(self, matched):
        super().__init__()
        self.matched = matched
        self.query = ""

    def count(self, query):
        if "information_schema.COLUMNS" in query:
            self.query = query
            return self.matched
        return super().count(query)


class AssistContextDb(FakeDb):
    def __init__(self, *, rows, scoped=None, ppa=0, table_exists=True,
                 invalid=0, duplicates=0, interval_mismatches=0):
        super().__init__(ppa=ppa)
        self.rows = rows
        self.scoped = rows if scoped is None else scoped
        self.table_exists = table_exists
        self.invalid = invalid
        self.duplicates = duplicates
        self.interval_mismatches = interval_mismatches
        self.queries = []

    def count(self, query):
        self.queries.append(query)
        if "information_schema.TABLES" in query:
            return int(self.table_exists)
        if "LEFT JOIN ktp_matches" in query:
            return self.interval_mismatches
        if ") duplicates" in query:
            return self.duplicates
        if "UNIX_TIMESTAMP(event_time)" in query:
            return self.invalid
        if "BINARY match_id = BINARY" in query:
            return self.scoped
        if "ktp_assist_events" in query:
            return self.rows
        return super().count(query)


class TaggedCountDb(FakeDb):
    def __init__(self, code, **counts):
        super().__init__()
        self.code = code
        self.counts = counts
        self.queries = []

    def count(self, query):
        self.queries.append(query)
        for name, value in self.counts.items():
            if f"/* {self.code}:{name} */" in query:
                return value
        return super().count(query)


def _carried(db, code="assist", *, emitted, table=_PPA, other=_PA):
    return assertions.check_carried(db, code, emitted=emitted, table=table,
                                    other_table=other)


# -- the three-way verdict -------------------------------------------------


def test_every_emitted_line_carried_is_ok():
    assert _carried(FakeDb(ppa=7), emitted=7)["status"] == "ok"


def test_partial_loss_is_a_pipeline_failure():
    """The one a `>= 1` check waves through. The unflushed-queue bug wrote 39
    rows for 47 events and would have passed a minimum-count assertion."""
    v = _carried(FakeDb(ppa=39), emitted=47)
    assert v["status"] == "pipeline"
    assert "39 row(s)" in v["detail"]


def test_nothing_emitted_is_not_exercised_rather_than_a_failure():
    """Bot AI decides whether the scenario happens. Calling an empty log a
    pipeline defect trains people to ignore the lane."""
    v = _carried(FakeDb(ppa=0), "cap_break", emitted=0, table=_PA, other=_PPA)
    assert v["status"] == "not_exercised"
    assert "did not produce the scenario" in v["detail"]


def test_flag_state_pipeline_requires_exact_carry_and_a_baseline():
    assert assertions.check_flag_states(
        FlagStateDb(rows=7, initial=5), emitted=7
    )["status"] == "ok"
    assert assertions.check_flag_states(
        FlagStateDb(rows=6, initial=5), emitted=7
    )["status"] == "pipeline"
    assert assertions.check_flag_states(
        FlagStateDb(rows=7, initial=0), emitted=7
    )["status"] == "pipeline"


def test_position_samples_compare_only_the_driven_match():
    db = QueryCaptureDb(rows=12)
    verdict = assertions.check_position_samples(
        db, emitted=12, match_id="1787019402-TEST")
    assert verdict["status"] == "ok"
    assert db.queries == [
        "SELECT COUNT(*) FROM ktp_position_samples "
        "WHERE match_id = '1787019402-TEST'"
    ]


def test_position_cadence_uses_snapshot_ticks_not_player_lifecycle_gaps():
    db = CadenceDb([0, 2, 4, 6, 8])
    verdict = assertions.check_position_cadence(
        db, match_id="1787019402-TEST", half=1
    )
    assert verdict["status"] == "ok"
    assert verdict["median_seconds"] == 2.0
    assert verdict["p95_jitter_seconds"] == 0.0
    assert "SELECT DISTINCT game_time" in db.query
    assert "player_id" not in db.query


def test_position_cadence_rejects_a_dropped_snapshot_tick():
    verdict = assertions.check_position_cadence(
        CadenceDb([0, 2, 7, 9]), match_id="1787019402-TEST", half=1
    )
    assert verdict["status"] == "pipeline"
    assert verdict["p95_jitter_seconds"] == 3.0


def test_objective_lifecycle_accepts_start_complete_and_start_stop():
    verdict = assertions.check_objective_attempts(
        TelemetryDb(objective={
            "rows": 4, "starts": 2, "completes": 1, "stops": 1,
        }),
        emitted=4, match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "ok"
    assert (verdict["starts"], verdict["completes"], verdict["stops"]) == (2, 1, 1)
    db = TelemetryDb(objective={"rows": 0})
    assertions.check_objective_attempts(
        db, emitted=0, match_id="1787019402-TEST", half=1,
    )
    invalid_query = next(query for query in db.queries if "flag_name IS NULL" in query)
    for clause in (
        "attempt_id IS NULL", "TRIM(flag_name) = ''", "TRIM(map_name) = ''",
        "allies_in_zone IS NULL", "axis_in_zone IS NULL",
        "NOT (UNIX_TIMESTAMP(event_time) <=> event_epoch)",
        "attempt_id <> producer_sequence", "allies_in_zone <= 0",
        "event_kind IN ('complete','stop') AND attempt_id >= producer_sequence",
        "stop_reason IS NULL", "event_kind<>'stop'",
    ):
        assert clause in invalid_query


def test_objective_lifecycle_rejects_terminal_before_start():
    verdict = assertions.check_objective_attempts(
        TelemetryDb(objective={
            "rows": 2, "starts": 1, "completes": 1,
            "invalid_sequence_order": 1,
        }),
        emitted=2, match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "pipeline"
    assert verdict["invalid_sequence_order"] == 1


def test_objective_wire_witness_requires_all_four_exact_lifecycles():
    rows = [
        {"attempt_id": attempt, "event_kind": kind, "stop_reason": reason,
         "producer_sequence": sequence}
        for attempt, kind, reason, sequence in (
            (2, "start", None, 2), (2, "complete", None, 3),
            (4, "start", None, 4), (4, "stop", "capture_stopped", 5),
            (6, "start", None, 6), (6, "stop", "context_reset", 7),
            (1, "complete", None, 8),
        )
    ]
    db = TelemetryDb(
        objective={"rows": 7, "starts": 3, "completes": 2, "stops": 2},
        objective_witness_rows=rows,
    )
    verdict = assertions.check_objective_attempt_witness(
        db, match_id="objective-witness-TEST", half=1,
    )
    assert verdict["status"] == "ok"
    assert verdict["scenario_mismatches"] == 0
    assert verdict["orphan_start_rows"] == 0

    rows[-1]["producer_sequence"] = 7
    broken = assertions.check_objective_attempt_witness(
        TelemetryDb(
            objective={"rows": 7, "starts": 3, "completes": 2, "stops": 2},
            objective_witness_rows=rows,
        ),
        match_id="objective-witness-TEST", half=1,
    )
    assert broken["status"] == "pipeline"
    assert broken["scenario_mismatches"] == 1


def test_grenade_lifecycle_accepts_allowed_entities_and_rejects_rockets():
    witness_rows = [
        {"entindex": 101, "serial": 10001, "weapon_id": 13,
         "weapon_type": "handgrenade", "entity_kind": kind}
        for kind in ("tracked", "removed")
    ]
    healthy = TelemetryDb(grenade={
        "rows": 7, "entities": 4, "incomplete": 1,
    }, witness_rows=witness_rows)
    assert assertions.check_grenade_entities(
        healthy, emitted=7, match_id="1787019402-TEST", half=1,
        expected_witnesses=[{
            "entindex": 101, "serial": 10001, "weapon_id": 13,
            "weapon_type": "handgrenade",
            "entity_kinds": ["tracked", "removed"],
        }],
    )["status"] == "ok"
    forbidden = TelemetryDb(grenade={
        "rows": 7, "entities": 4, "incomplete": 1, "invalid": 1,
        "forbidden": 1,
    })
    verdict = assertions.check_grenade_entities(
        forbidden, emitted=7, match_id="1787019402-TEST", half=1
    )
    assert verdict["status"] == "pipeline"
    assert verdict["forbidden_weapons"] == 1


def test_grenade_witness_keys_do_not_accept_crossed_entindex_serial_pairs():
    crossed = TelemetryDb(
        grenade={"rows": 2, "entities": 2, "incomplete": 0},
        witness_rows=[
            {"entindex": 101, "serial": 10002, "weapon_id": 13,
             "weapon_type": "handgrenade", "entity_kind": "tracked"},
            {"entindex": 102, "serial": 10001, "weapon_id": 13,
             "weapon_type": "handgrenade", "entity_kind": "removed"},
        ],
    )
    verdict = assertions.check_grenade_entities(
        crossed, emitted=2, match_id="1787019402-TEST", half=1,
        expected_witnesses=[{
            "entindex": 101, "serial": 10001, "weapon_id": 13,
            "weapon_type": "handgrenade",
            "entity_kinds": ["tracked", "removed"],
        }],
    )
    assert verdict["status"] == "pipeline"
    assert verdict["witness_mismatches"] > 0
    assert any("entindex=101 AND serial=10001" in query for query in crossed.queries)


def test_life_events_require_exact_valid_start_and_death_coverage():
    assert assertions.check_life_events(
        LifeEventDb(rows=20, starts=12, deaths=8), emitted=20
    )["status"] == "ok"
    assert assertions.check_life_events(
        LifeEventDb(rows=19, starts=12, deaths=7), emitted=20
    )["status"] == "pipeline"
    assert assertions.check_life_events(
        LifeEventDb(rows=20, starts=12, deaths=8, invalid=1), emitted=20
    )["status"] == "pipeline"
    assert assertions.check_life_events(
        LifeEventDb(rows=20, starts=20, deaths=0), emitted=20
    )["status"] == "pipeline"


@pytest.mark.parametrize(
    ("checker", "code"),
    [
        (assertions.check_frag_producer_clocks, "frag_producer_clocks"),
        (assertions.check_damage_producer_clocks, "damage_producer_clocks"),
    ],
)
def test_target_producer_clocks_require_exact_context_and_interval(
        checker, code):
    db = TaggedCountDb(
        code, candidates=6, exact=6, invalid_clocks=0,
        interval_mismatches=0,
    )
    verdict = checker(
        db, emitted=6, match_id="1787019402-TEST", half=1
    )

    assert verdict["status"] == "ok"
    assert verdict["clocked_rows"] == 6
    sql = "\n".join(db.queries)
    assert "BINARY e.producer_match_id = BINARY '1787019402-TEST'" in sql
    assert "e.producer_half = 1" in sql
    assert "e.game_time IS NULL" in sql
    assert "e.event_epoch IS NULL" in sql
    assert "UNIX_TIMESTAMP(m.start_time)" in sql
    assert "UNIX_TIMESTAMP(m.end_time)" in sql


@pytest.mark.parametrize(
    ("counts", "field"),
    [
        ({"candidates": 6, "exact": 5, "invalid_clocks": 0,
          "interval_mismatches": 0}, "wrong_context"),
        ({"candidates": 6, "exact": 6, "invalid_clocks": 1,
          "interval_mismatches": 0}, "invalid_clocks"),
        ({"candidates": 6, "exact": 6, "invalid_clocks": 0,
          "interval_mismatches": 1}, "interval_mismatches"),
    ],
)
@pytest.mark.parametrize(
    ("checker", "code"),
    [
        (assertions.check_frag_producer_clocks, "frag_producer_clocks"),
        (assertions.check_damage_producer_clocks, "damage_producer_clocks"),
    ],
)
def test_target_producer_clocks_fail_closed(checker, code, counts, field):
    verdict = checker(
        TaggedCountDb(code, **counts), emitted=6,
        match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "pipeline"
    assert verdict[field] == 1
    assert verdict["clocked_rows"] == 5


def test_target_producer_clock_check_does_not_reject_unscoped_legacy_rows():
    db = TaggedCountDb(
        "damage_producer_clocks", candidates=4, exact=4,
        invalid_clocks=0, interval_mismatches=0,
    )
    verdict = assertions.check_damage_producer_clocks(
        db, emitted=4, match_id="target-TEST", half=1
    )
    assert verdict["status"] == "ok"
    candidate_query = next(
        query for query in db.queries
        if "/* damage_producer_clocks:candidates */" in query
    )
    assert "e.match_id" in candidate_query
    assert "e.producer_match_id" in candidate_query
    assert "IS NULL" not in candidate_query


def test_life_event_context_requires_exact_half_and_event_time_interval():
    db = TaggedCountDb(
        "life_event_context", candidates=8, exact=8, invalid=0,
        starts=4, death_ends=4, interval_mismatches=0,
    )
    verdict = assertions.check_life_event_context(
        db, emitted=8, match_id="1787019402-TEST", half=1
    )
    assert verdict["status"] == "ok"
    assert verdict["clocked_rows"] == 8
    sql = "\n".join(db.queries)
    assert "BINARY le.match_id = BINARY '1787019402-TEST'" in sql
    assert "le.half = 1" in sql
    assert "UNIX_TIMESTAMP(le.event_time) = le.event_epoch" in sql
    assert "le.event_time >= m.start_time" in sql
    assert "le.event_time <= m.end_time" in sql


@pytest.mark.parametrize(
    ("counts", "field"),
    [
        ({"candidates": 8, "exact": 7, "invalid": 0, "starts": 4,
          "death_ends": 3, "interval_mismatches": 0}, "wrong_context"),
        ({"candidates": 8, "exact": 8, "invalid": 1, "starts": 4,
          "death_ends": 4, "interval_mismatches": 0}, "invalid"),
        ({"candidates": 8, "exact": 8, "invalid": 0, "starts": 4,
          "death_ends": 4, "interval_mismatches": 1}, "interval_mismatches"),
        ({"candidates": 8, "exact": 8, "invalid": 0, "starts": 8,
          "death_ends": 0, "interval_mismatches": 0}, "death_ends"),
    ],
)
def test_life_event_context_fails_closed(counts, field):
    verdict = assertions.check_life_event_context(
        TaggedCountDb("life_event_context", **counts), emitted=8,
        match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "pipeline"
    if field == "death_ends":
        assert verdict[field] == 0
    else:
        assert verdict[field] == 1


def test_migration_017_schema_preserves_truthful_legacy_nullability():
    verdict = assertions.check_capture_clock_schema(CaptureSchemaDb(matched=22))
    assert verdict["status"] == "ok"
    assert verdict["expected"] == 22


def test_migration_017_schema_rejects_a_missing_or_wrongly_nonnull_column():
    db = CaptureSchemaDb(matched=21)
    verdict = assertions.check_capture_clock_schema(db)
    assert verdict["status"] == "pipeline"
    assert "IS_NULLABLE = 'YES'" in db.query
    assert "IS_NULLABLE = 'NO'" in db.query


def test_assist_context_is_exact_and_distinct_from_generic_ppa_rows():
    # One valid diagnostic assist may exist in addition to the two clean-match
    # canonical rows. Global shape/interval integrity still applies to all three
    # while the clean verdict compares only its requested match and half.
    verdict = assertions.check_assist_context(
        AssistContextDb(rows=3, scoped=2, ppa=3), emitted=2,
        match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "ok"
    assert verdict["rows"] == 3
    assert verdict["scoped_rows"] == 2
    assert verdict["other_context_rows"] == 1
    assert verdict["wrong_context"] == 0
    assert verdict["generic_ppa_rows"] == 3


def test_assist_context_zero_is_not_a_false_pass_or_false_fact():
    empty = assertions.check_assist_context(
        AssistContextDb(rows=0), emitted=0,
        match_id="1787019402-TEST", half=1,
    )
    assert empty["status"] == "not_exercised"

    false_fact = assertions.check_assist_context(
        AssistContextDb(rows=1, scoped=1), emitted=0,
        match_id="1787019402-TEST", half=1,
    )
    assert false_fact["status"] == "pipeline"


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"rows": 2, "scoped": 1}, "wrong_context"),
        ({"rows": 2, "invalid": 1}, "invalid"),
        ({"rows": 2, "duplicates": 1}, "duplicate_keys"),
        ({"rows": 2, "interval_mismatches": 1}, "interval_mismatches"),
    ],
)
def test_assist_context_rejects_wrong_half_clock_shape_or_duplicates(
        overrides, field):
    verdict = assertions.check_assist_context(
        AssistContextDb(**overrides), emitted=2,
        match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "pipeline"
    assert verdict[field] > 0


def test_assist_context_requires_migration_017_table():
    verdict = assertions.check_assist_context(
        AssistContextDb(rows=0, table_exists=False), emitted=1,
        match_id="1787019402-TEST", half=1,
    )
    assert verdict["status"] == "pipeline"
    assert "migration 017" in verdict["detail"]


def test_missing_lane_b_weaponstats_is_a_pipeline_failure():
    v = assertions.check_statsme_flushed(
        FakeDb(), source_rows_by_context={("test-match", 1): 0}
    )
    assert v["status"] == "pipeline"
    assert "compile flag" in v["detail"]


class MatchStatsDb:
    def __init__(self, *, rows=12, mismatches=0, total_mismatches=0,
                 statsme=0, statsme_contexts=None):
        self.rows = rows
        self.mismatches = mismatches
        self.total_mismatches = total_mismatches
        self.statsme = statsme
        self.statsme_contexts = statsme_contexts or {}
        self.queries = []

    def count(self, query):
        self.queries.append(query)
        if "lane_b_match_stats_source_mismatch" in query:
            return self.mismatches
        if "lane_b_match_stats_total_mismatch" in query:
            return self.total_mismatches
        if "ktp_match_stats" in query:
            return self.rows
        if "Events_Statsme" in query and "WHERE BINARY match_id" in query:
            for (match_id, half), count in self.statsme_contexts.items():
                if (f"BINARY '{match_id}'" in query
                        and f"half = {half}" in query):
                    return count
            return 0
        if "Events_Statsme" in query:
            return self.statsme
        return 0


def test_statsme_requires_match_attribution_when_context_is_supplied():
    verdict = assertions.check_statsme_flushed(
        MatchStatsDb(statsme=64),
        source_rows_by_context={("clean-TEST", 1): 64},
    )
    assert verdict["status"] == "pipeline"
    assert "source=64 db=0" in verdict["detail"]


def test_statsme_attribution_ignores_valid_rows_from_diagnostic_match():
    verdict = assertions.check_statsme_flushed(
        MatchStatsDb(
            statsme=84,
            statsme_contexts={
                ("clean-TEST", 1): 64,
                ("diagnostic-TEST", 1): 20,
            },
        ),
        source_rows_by_context={
            ("clean-TEST", 1): 64,
            ("diagnostic-TEST", 1): 20,
        },
    )
    assert verdict["status"] == "ok"
    assert verdict["rows"] == 84
    assert verdict["known_context_rows"] == 84
    assert verdict["unexpected_rows"] == 0


def test_statsme_rejects_empty_clean_source_even_when_diagnostic_is_active():
    verdict = assertions.check_statsme_flushed(
        MatchStatsDb(
            statsme=20,
            statsme_contexts={
                ("clean-TEST", 1): 0,
                ("diagnostic-TEST", 1): 20,
            },
        ),
        source_rows_by_context={
            ("clean-TEST", 1): 0,
            ("diagnostic-TEST", 1): 20,
        },
    )

    assert verdict["status"] == "pipeline"
    assert "clean-TEST half=1" in verdict["detail"]


def test_statsme_rejects_empty_diagnostic_source_even_when_clean_is_active():
    verdict = assertions.check_statsme_flushed(
        MatchStatsDb(
            statsme=64,
            statsme_contexts={
                ("clean-TEST", 1): 64,
                ("diagnostic-TEST", 1): 0,
            },
        ),
        source_rows_by_context={
            ("clean-TEST", 1): 64,
            ("diagnostic-TEST", 1): 0,
        },
    )

    assert verdict["status"] == "pipeline"
    assert "diagnostic-TEST half=1" in verdict["detail"]


def test_statsme_rejects_unattributed_or_foreign_rows():
    verdict = assertions.check_statsme_flushed(
        MatchStatsDb(
            statsme=85,
            statsme_contexts={
                ("clean-TEST", 1): 64,
                ("diagnostic-TEST", 1): 20,
            },
        ),
        source_rows_by_context={
            ("clean-TEST", 1): 64,
            ("diagnostic-TEST", 1): 20,
        },
    )

    assert verdict["status"] == "pipeline"
    assert verdict["unexpected_rows"] == 1
    assert "outside exercised contexts=1" in verdict["detail"]


def test_statsme_rejects_duplicated_diagnostic_rows():
    verdict = assertions.check_statsme_flushed(
        MatchStatsDb(
            statsme=85,
            statsme_contexts={
                ("clean-TEST", 1): 64,
                ("diagnostic-TEST", 1): 21,
            },
        ),
        source_rows_by_context={
            ("clean-TEST", 1): 64,
            ("diagnostic-TEST", 1): 20,
        },
    )

    assert verdict["status"] == "pipeline"
    assert verdict["unexpected_rows"] == 0
    assert "diagnostic-TEST half=1: source=20 db=21" in verdict["detail"]


def test_statsme_post_match_replay_is_a_separate_pipeline_failure():
    clean = assertions.check_statsme_unattributed_replay(post_match_lines=0)
    replay = assertions.check_statsme_unattributed_replay(post_match_lines=47)

    assert clean["status"] == "ok"
    assert replay["status"] == "pipeline"
    assert replay["rows"] == 47
    assert "before the next match start" in replay["detail"]


def test_match_stats_cache_reconciles_with_canonical_events():
    db = MatchStatsDb()
    verdict = assertions.check_match_stats_reconciled(db, match_id="test-match")
    assert verdict["status"] == "ok"
    source_query = next(
        query for query in db.queries
        if "lane_b_match_stats_source_mismatch" in query
    )
    assert "match_id=ms.match_id" not in source_query
    assert source_query.count("match_id='test-match'") == 6


def test_match_stats_cache_mismatch_fails():
    verdict = assertions.check_match_stats_reconciled(
        MatchStatsDb(mismatches=1), match_id="test-match")
    assert verdict["status"] == "pipeline"
    assert "canonical events" in verdict["detail"]


class FragContextDb:
    def __init__(self, rows, claimed):
        self.rows = rows
        self.claimed = claimed

    def count(self, query):
        return self.claimed if "frag_context_recorded" in query else self.rows


def test_every_frag_context_is_claimed_once():
    verdict = assertions.check_frag_context_claimed(
        FragContextDb(rows=48, claimed=43), emitted=47,
        expected_unmatched=4)
    assert verdict["status"] == "ok"
    assert verdict["expected_rows"] == 43


def test_unclaimed_frag_context_fails_the_lane():
    verdict = assertions.check_frag_context_claimed(
        FragContextDb(rows=48, claimed=42), emitted=47,
        expected_unmatched=4)
    assert verdict["status"] == "pipeline"
    assert "should claim 43" in verdict["detail"]


def test_extra_frag_no_row_warning_fails_instead_of_shrinking_denominator():
    verdict = assertions.check_frag_context_diagnostics(
        expected=3, observed=4,
        expected_identities=["1->2:amerknife"] * 3,
        observed_identities=["1->2:amerknife"] * 3 + ["7->8:grenade"],
        unresolved_expected=[], unparsed_observed=[],
    )

    assert verdict["status"] == "pipeline"
    assert verdict["expected_synthetic_unmatched"] == 3
    assert verdict["observed_unmatched"] == 4
    assert "unexpected no-row warning" in verdict["detail"]


def test_missing_expected_frag_no_row_warning_fails():
    verdict = assertions.check_frag_context_diagnostics(
        expected=3, observed=2,
        expected_identities=["1->2:amerknife"] * 3,
        observed_identities=["1->2:amerknife"] * 2,
        unresolved_expected=[], unparsed_observed=[],
    )

    assert verdict["status"] == "pipeline"
    assert "expected no-row warning(s) are missing" in verdict["detail"]


def test_exact_breakdrive_frag_diagnostics_pass():
    verdict = assertions.check_frag_context_diagnostics(
        expected=3, observed=3,
        expected_identities=["1->2:amerknife", "1->3:amerknife",
                             "1->3:amerknife"],
        observed_identities=["1->3:amerknife", "1->2:amerknife",
                             "1->3:amerknife"],
        unresolved_expected=[], unparsed_observed=[],
    )

    assert verdict["status"] == "ok"


def test_same_count_wrong_frag_warning_identity_fails():
    verdict = assertions.check_frag_context_diagnostics(
        expected=3, observed=3,
        expected_identities=["1->2:amerknife", "1->3:amerknife",
                             "1->3:amerknife"],
        observed_identities=["1->2:amerknife", "1->3:amerknife",
                             "7->8:grenade"],
        unresolved_expected=[], unparsed_observed=[],
    )

    assert verdict["status"] == "pipeline"
    assert verdict["missing_identities"] == ["1->3:amerknife"]
    assert verdict["unexpected_identities"] == ["7->8:grenade"]
    assert "count matches but identities do not" in verdict["detail"]


def test_duplicate_frag_warning_multiplicity_is_strict():
    verdict = assertions.check_frag_context_diagnostics(
        expected=2, observed=2,
        expected_identities=["1->2:amerknife", "1->2:amerknife"],
        observed_identities=["1->2:amerknife", "1->9:amerknife"],
        unresolved_expected=[], unparsed_observed=[],
    )

    assert verdict["status"] == "pipeline"
    assert verdict["missing_identities"] == ["1->2:amerknife"]


def test_unresolved_expected_frag_identity_fails_closed():
    verdict = assertions.check_frag_context_diagnostics(
        expected=1, observed=1,
        expected_identities=[], observed_identities=["1->2:amerknife"],
        unresolved_expected=[{"marker": "[BD] kill flag=1", "reason": "missing"}],
        unparsed_observed=[],
    )

    assert verdict["status"] == "pipeline"
    assert verdict["unresolved_expected"]


def test_frag_producer_clocks_use_expected_canonical_denominator():
    db = TaggedCountDb(
        "frag_producer_clocks", candidates=63, exact=63,
        invalid_clocks=0, interval_mismatches=0,
    )

    verdict = assertions.check_frag_producer_clocks(
        db, emitted=66, expected_unmatched=3,
        match_id="1787019402-TEST", half=1,
    )

    assert verdict["status"] == "ok"
    assert verdict["emitted"] == 66
    assert verdict["expected_synthetic_unmatched"] == 3
    assert verdict["expected_rows"] == 63
    assert verdict["clocked_rows"] == 63


def test_nothing_emitted_but_rows_present_still_flags_the_flag_inversion():
    """The flag invariant is about configuration, not volume, so it is checked
    even when the run exercised nothing."""
    v = _carried(FakeDb(ppa=3), "cap_break", emitted=0, table=_PA, other=_PPA)
    assert v["status"] == "pipeline"


def test_rows_in_both_tables_is_a_pipeline_failure():
    v = _carried(FakeDb(ppa=5, pa=5), emitted=5)
    assert v["status"] == "pipeline"
    assert "wrong way" in v["detail"]


# -- assists ---------------------------------------------------------------


def test_assists_pass_when_recorded_in_the_right_table():
    rows = assertions.assert_assists_recorded(FakeDb(ppa=5))
    assert rows.ppa == 5


def test_no_assists_fails_and_says_where_to_look():
    """A zero is ambiguous between capture and daemon, so the message has to
    name both sides — that ambiguity cost a session to resolve once already."""
    with pytest.raises(AssertionError) as e:
        assertions.assert_assists_recorded(FakeDb(ppa=0))
    assert "IgnoreBots" in str(e.value)
    assert "capture-side" in str(e.value)


def test_assist_in_both_tables_is_a_failure_even_with_plenty_of_rows():
    """The flag-inversion invariant. Both flags set records every assist twice
    and applies the reward twice — silent rating corruption, no error."""
    with pytest.raises(AssertionError) as e:
        assertions.assert_assists_recorded(FakeDb(ppa=5, pa=5))
    assert "exactly 0" in str(e.value)
    assert "twice" in str(e.value)


# -- cap breaks ------------------------------------------------------------


def test_breaks_pass_when_recorded_as_a_player_action():
    assert assertions.assert_breaks_recorded(FakeDb(pa=1)).pa == 1


def test_break_in_the_player_player_table_is_a_failure():
    """Mirror image of the assist invariant. A break has no victim, so a PPA
    row means it is being attributed against a meaningless second player."""
    with pytest.raises(AssertionError) as e:
        assertions.assert_breaks_recorded(FakeDb(pa=1, ppa=1))
    assert "no victim" in str(e.value)


def test_missing_break_says_it_may_just_be_rare():
    """Breaks need a capper killed mid-capture. The message must not send
    someone hunting a pipeline bug when the bots simply never produced one."""
    with pytest.raises(AssertionError) as e:
        assertions.assert_breaks_recorded(FakeDb(pa=0))
    assert "rarer" in str(e.value)


# -- positions -------------------------------------------------------------


def test_varied_in_bounds_positions_pass():
    stats = assertions.assert_positions_populated(
        FakeDb(positions=(5, 0, 0, 5, 2983)), "assist",
        table="hlstats_Events_PlayerPlayerActions")
    assert stats["distinct"] == 5


def test_all_null_positions_fail():
    """Every row NULL is `ksc_origin_str` failing its read and omitting the
    property — emitting works, the origin lookup does not."""
    with pytest.raises(AssertionError, match="NULL positions"):
        assertions.assert_positions_populated(
            FakeDb(positions=(5, 5, 0, 1, 0)), "assist",
            table="hlstats_Events_PlayerPlayerActions")


def test_all_zero_positions_fail():
    """The deployment plan's explicit check. `ksc_origin_str` returns false
    rather than zeros on a failed read, so all-zero means the guard was
    bypassed, not that it fired."""
    with pytest.raises(AssertionError, match="0 0 0"):
        assertions.assert_positions_populated(
            FakeDb(positions=(5, 0, 5, 1, 0)), "assist",
            table="hlstats_Events_PlayerPlayerActions")


def test_one_repeated_position_fails():
    with pytest.raises(AssertionError, match="share one position"):
        assertions.assert_positions_populated(
            FakeDb(positions=(5, 0, 0, 1, 900)), "assist",
            table="hlstats_Events_PlayerPlayerActions")


def test_a_single_row_at_one_position_is_fine():
    """cap_breaks are rare enough that one row is a normal outcome, and one row
    trivially has one distinct position. Failing that would make the rarest
    real success look like a bug."""
    stats = assertions.assert_positions_populated(
        FakeDb(positions=(1, 0, 0, 1, 418)), "cap_break",
        table="hlstats_Events_PlayerActions")
    assert stats["rows"] == 1


def test_out_of_world_positions_fail():
    """Beyond GoldSrc's ±16384 is a misread — a struct offset or a truncated
    string — not a large map."""
    with pytest.raises(AssertionError, match="world"):
        assertions.assert_positions_populated(
            FakeDb(positions=(5, 0, 0, 5, 99999)), "assist",
            table="hlstats_Events_PlayerPlayerActions")


# -- regression and buffer -------------------------------------------------


def test_baseline_requires_frags_and_players():
    assert assertions.assert_baseline_still_flows(
        FakeDb(frags=47, players=16)) == {"frags": 47, "players": 16}


def test_no_frags_fails_loudly():
    """A branch that adds assists while breaking the frag path is the
    regression worth catching; without this the run could go green on it."""
    with pytest.raises(AssertionError, match="Events_Frags"):
        assertions.assert_baseline_still_flows(FakeDb(frags=0, players=16))


def test_no_players_points_at_the_server_row():
    """0 players is almost always a missing/mismatched hlstats_Servers row, not
    anything to do with capture. Saying so saves the wrong investigation."""
    with pytest.raises(AssertionError, match="hlstats_Servers"):
        assertions.assert_baseline_still_flows(FakeDb(frags=0, players=0))


def test_dropped_capture_lines_fail_the_run():
    """A drop means every other count is a lower bound on an unknown quantity,
    so the run cannot be interpreted even though the pipeline "worked"."""
    with pytest.raises(AssertionError, match="buffer-overflow"):
        assertions.assert_no_dropped_lines(
            'L 08/10/2026 - 04:00:00: [KTP-STATS] dropped 3 capture line(s)')


def test_a_clean_log_passes():
    assertions.assert_no_dropped_lines('"A<1><BOT><Allies>" killed "B<2><BOT><Axis>"')


class ContextClearDb:
    def __init__(self, *, frags, teamkills, tagged_frags, tagged_teamkills):
        self.frags = frags
        self.teamkills = teamkills
        self.tagged_frags = tagged_frags
        self.tagged_teamkills = tagged_teamkills

    def count(self, query):
        if "hlstats_Events_Teamkills" in query:
            return self.tagged_teamkills if "WHERE match_id" in query else self.teamkills
        if "hlstats_Events_Frags" in query:
            return self.tagged_frags if "WHERE match_id" in query else self.frags
        raise AssertionError(f"unexpected query: {query}")


def _kill_window(*, frags=(0, 78, 1), teamkills=(0, 5, 0),
                 unclassified=(0, 0, 0)):
    names = ("before", "during", "after")
    return {
        "frags": dict(zip(names, frags)),
        "teamkills": dict(zip(names, teamkills)),
        "unclassified": dict(zip(names, unclassified)),
    }


def test_context_clear_reconciles_84_kills_as_79_frags_plus_5_teamkills():
    verdict = assertions.check_untagged_after_match(
        ContextClearDb(frags=79, teamkills=5,
                       tagged_frags=78, tagged_teamkills=5),
        match_id="target-TEST", kill_window=_kill_window(),
    )
    assert verdict["status"] == "ok"
    assert verdict["total_frags"] == 79
    assert verdict["total_teamkills"] == 5


def test_context_clear_allows_freeze_kills_to_be_unscoped_within_match_bounds():
    verdict = assertions.check_untagged_after_match(
        ContextClearDb(frags=79, teamkills=5,
                       tagged_frags=74, tagged_teamkills=3),
        match_id="target-TEST", kill_window=_kill_window(),
    )
    assert verdict["status"] == "ok"


def test_context_clear_rejects_wrong_table_even_when_combined_total_matches():
    verdict = assertions.check_untagged_after_match(
        ContextClearDb(frags=80, teamkills=4,
                       tagged_frags=78, tagged_teamkills=4),
        match_id="target-TEST", kill_window=_kill_window(),
    )
    assert verdict["status"] == "pipeline"
    assert "Each table must reconcile exactly" in verdict["detail"]


def test_context_clear_rejects_frag_or_teamkill_tag_above_match_window():
    for tagged_frags, tagged_teamkills in ((79, 5), (78, 6)):
        verdict = assertions.check_untagged_after_match(
            ContextClearDb(frags=79, teamkills=5,
                           tagged_frags=tagged_frags,
                           tagged_teamkills=tagged_teamkills),
            match_id="target-TEST", kill_window=_kill_window(),
        )
        assert verdict["status"] == "pipeline"
        assert "above the ordered" in verdict["detail"]


def test_context_clear_fails_closed_on_unclassified_engine_kill():
    verdict = assertions.check_untagged_after_match(
        ContextClearDb(frags=79, teamkills=5,
                       tagged_frags=78, tagged_teamkills=5),
        match_id="target-TEST",
        kill_window=_kill_window(unclassified=(0, 1, 0)),
    )
    assert verdict["status"] == "pipeline"
    assert "refusing to guess" in verdict["detail"]


def test_context_clear_without_post_match_kill_is_not_exercised():
    verdict = assertions.check_untagged_after_match(
        ContextClearDb(frags=78, teamkills=5,
                       tagged_frags=78, tagged_teamkills=5),
        match_id="target-TEST",
        kill_window=_kill_window(frags=(0, 78, 0)),
    )
    assert verdict["status"] == "not_exercised"


def test_context_clear_without_post_probe_still_fails_on_table_loss():
    verdict = assertions.check_untagged_after_match(
        ContextClearDb(frags=78, teamkills=4,
                       tagged_frags=78, tagged_teamkills=4),
        match_id="target-TEST",
        kill_window=_kill_window(frags=(0, 78, 0)),
    )
    assert verdict["status"] == "pipeline"
    assert "Each table must reconcile exactly" in verdict["detail"]


class DamageLedgerDb(FakeDb):
    """Schema pinned before or after migration 032; records the violations query."""

    def __init__(self, *, has_wave1: bool):
        super().__init__()
        self._has_wave1 = has_wave1
        self.violations_query = None

    def count(self, query):
        if "information_schema.TABLES" in query:
            return 1
        if "information_schema.COLUMNS" in query:
            return 1 if self._has_wave1 else 0
        if "damage_capped > 100" in query:
            self.violations_query = query
            return 0
        return 5


def test_damage_ledger_check_only_queries_wave1_columns_when_migrated():
    # The corpus lane replays against a schema pinned at migration 022; the
    # wave 1 clause must not reach MySQL there (Unknown column 'damage_applied').
    old = DamageLedgerDb(has_wave1=False)
    assert assertions.check_damage_ledger(old, emitted=5)["status"] == "ok"
    assert "damage_applied" not in old.violations_query
    new = DamageLedgerDb(has_wave1=True)
    assert assertions.check_damage_ledger(new, emitted=5)["status"] == "ok"
    assert "damage_applied > damage" in new.violations_query
    assert "health_after > health_before" in new.violations_query


class HitRegDb(FakeDb):
    """Target-state column present or not; N detail rows; one (clean, registered) window row."""

    def __init__(self, *, has_target: bool = True, detail_rows: int = 120,
                 clean: int = 102, registered: int = 102):
        super().__init__()
        self._has_target, self._detail_rows = has_target, detail_rows
        self._clean, self._registered = clean, registered
        self.rate_query = None

    def count(self, query):
        if "information_schema.COLUMNS" in query:
            return 1 if self._has_target else 0
        if "tgt_dead IS NOT NULL" in query:
            return self._detail_rows
        return 0

    def sql(self, query):
        self.rate_query = query
        return "clean_hits\tregistered\tshielded_hits\n%d\t%d\t0\n" % (self._clean, self._registered)


def _hitreg(db, **kw):
    return assertions.check_hit_registration(db, match_id="1789521063-TEST", half=1, **kw)


def test_hit_registration_passes_at_the_measured_bot_figure():
    """Run 35042631421: 102/102 clean live-enemy bot hits registered."""
    db = HitRegDb(clean=102, registered=102)
    v = _hitreg(db)
    assert v["status"] == "ok" and v["clean"] == 102
    # The clean-hit predicate is the investigation's, verbatim: live target,
    # opposing team, no trace flag, resolved victim, 300 ms damage window.
    q = db.rate_query
    for needle in ("tgt_dead = 0", "tgt_team <> s.shooter_team", "& 15) = 0",
                   "tgt_player_id IS NOT NULL", "BETWEEN s.game_time - 0.30",
                   "s.match_id = '1789521063-TEST'", "s.half = 1"):
        assert needle in q, needle


def test_hit_registration_tolerates_the_residual_but_not_a_step():
    # One attribution edge in 102 hits is the 0.1% residual writ large on a
    # bot sample; it must not fail the lane.
    assert _hitreg(HitRegDb(clean=102, registered=101))["status"] == "ok"
    # Losing one hit in twenty is a registration defect, whatever the sample.
    v = _hitreg(HitRegDb(clean=102, registered=96))
    assert v["status"] == "pipeline"
    assert "94.1%" in v["detail"] and "floor is 98%" in v["detail"]


def test_hit_registration_is_not_exercised_without_target_state():
    """Shot detail off leaves every tgt_* NULL. That is a coverage gap, not a
    pass and not a failure -- the lane did not test what it set out to."""
    v = _hitreg(HitRegDb(detail_rows=0))
    assert v["status"] == "not_exercised" and "--shot-detail 1" in v["detail"]
    v = _hitreg(HitRegDb(has_target=False))
    assert v["status"] == "not_exercised" and "migrate_030" in v["detail"]
    assert assertions.check_hit_registration(HitRegDb(), match_id=None, half=None)["status"] == "not_exercised"


def test_hit_registration_needs_enough_hits_to_judge_a_rate():
    v = _hitreg(HitRegDb(clean=30, registered=28))
    assert v["status"] == "not_exercised" and "under the 50" in v["detail"]
    assert _hitreg(HitRegDb(clean=30, registered=28), min_clean=20)["status"] == "pipeline"


class HitRows(FakeDb):
    """Runs the real rate query over rows: (victim, game_time, did damage land)."""

    def __init__(self, hits, players=((1, "Shooter"), (2, "Shielded"), (3, "Other"))):
        super().__init__()
        self.con = sqlite3.connect(":memory:")
        self.con.executescript("""
            CREATE TABLE hlstats_Players (playerId INT, lastName TEXT);
            CREATE TABLE ktp_damage_events (match_id TEXT, attacker_id INT, victim_id INT, game_time REAL);
            CREATE TABLE ktp_shot_events (match_id TEXT, half INT, player_id INT, tgt_player_id INT, game_time REAL,
                                          tgt_dead INT, tgt_team INT, shooter_team INT, trace_flags INT);""")
        self.con.executemany("INSERT INTO hlstats_Players VALUES (?, ?)", players)
        for victim, at, landed in hits:
            self.con.execute("INSERT INTO ktp_shot_events VALUES ('1789521063-TEST', 1, 1, ?, ?, 0, 2, 1, 0)", (victim, at))
            if landed:
                self.con.execute("INSERT INTO ktp_damage_events VALUES ('1789521063-TEST', 1, ?, ?)", (victim, at))

    def count(self, query):
        return 1 if "information_schema" in query else self.con.execute(query).fetchone()[0]

    def sql(self, query):
        cursor = self.con.execute(query)
        rows = [[c[0] for c in cursor.description], *cursor.fetchall()]
        return "\n".join("\t".join(str(v) for v in row) for row in rows)


GOOD_HITS = [(3, float(t), True) for t in range(100)]
SHIELD = [("Shielded", 200.0, 210.0)]
ON_THE_SHIELD = [(2, 200.0 + i / 3, False) for i in range(27)]


def test_hits_on_a_shielded_bot_do_not_fail_registration():
    db = HitRows(GOOD_HITS + ON_THE_SHIELD)
    assert _hitreg(db)["status"] == "pipeline"  # what the check said before it knew of the shield
    v = _hitreg(db, shielded=SHIELD)
    assert (v["status"], v["clean"], v["registered"]) == ("ok", 100, 100), v
    assert "27 hit(s) on a scenario's shielded bot left out" in v["detail"]


@pytest.mark.parametrize("lost", [
    [(3, 200.0 + i, False) for i in range(10)],    # another victim, inside the window
    [(2, 211.0 + i, False) for i in range(10)],    # the shielded bot, after the shield came off
    [(2, 190.0 + i / 2, False) for i in range(10)],  # and before it went on
])
def test_a_shield_hides_no_other_lost_hit(lost):
    v = _hitreg(HitRows(GOOD_HITS + ON_THE_SHIELD + lost), shielded=SHIELD)
    assert (v["status"], v["clean"], v["registered"]) == ("pipeline", 110, 100), v


def test_a_shield_cannot_pad_the_rate_or_the_sample():
    # Hits that did land inside the window leave with the rest, so they cannot dilute a failure.
    landed = [(2, 205.0, True)] * 500
    v = _hitreg(HitRows(GOOD_HITS + landed + [(3, 300.0, False)] * 5), shielded=SHIELD)
    assert (v["status"], v["clean"]) == ("pipeline", 105), v
    assert _hitreg(HitRows(GOOD_HITS[:30] + ON_THE_SHIELD), shielded=SHIELD)["status"] == "not_exercised"


def test_a_shield_name_two_players_share_covers_neither():
    twins = ((1, "Shooter"), (2, "Shielded"), (3, "Other"), (4, "Shielded"))
    assert _hitreg(HitRows(GOOD_HITS + ON_THE_SHIELD, twins), shielded=SHIELD)["status"] == "pipeline"


def test_life_events_tolerate_an_unstamped_producer_but_not_a_dead_round():
    # Merge order is harness -> daemon -> plugin, so the harness meets a plugin
    # that stamps round_live and one that does not. All-NULL is the column's
    # documented "unobservable", not a failure.
    unstamped = assertions.check_life_events(
        LifeEventDb(rows=20, starts=12, deaths=8), emitted=20)
    assert unstamped["status"] == "ok"
    assert "unstamped" in unstamped["detail"]

    stamped = assertions.check_life_events(
        LifeEventDb(rows=20, starts=12, deaths=8, stamped=20, live=18), emitted=20)
    assert stamped["status"] == "ok"
    assert stamped["round_live_live"] == 18

    # Stamped but never reaching 1 means the producer decided the round never
    # went live, which did not happen -- a wrong reading, not a missing one.
    dead = assertions.check_life_events(
        LifeEventDb(rows=20, starts=12, deaths=8, stamped=20, live=0), emitted=20)
    assert dead["status"] == "pipeline"
    assert "round_live_live=0" in dead["detail"]


class Schema26Db(FakeDb):
    """Schema-26 shot rows on a bot half, with each plumbing fault injectable."""

    def __init__(self, *, columns: int = 4, schema: int = 26, rows: int = 300,
                 targeted: int = 120, mismatched: int = 0, fabricated: int = 0,
                 unlag_column: bool = True, no_unlag: int = 0,
                 gap_column: bool = True, gap_fabricated: int = 0):
        super().__init__()
        self.__dict__.update(columns=columns, schema=schema, rows=rows,
                             targeted=targeted, mismatched=mismatched,
                             fabricated=fabricated, unlag_column=unlag_column,
                             no_unlag=no_unlag, gap_column=gap_column,
                             gap_fabricated=gap_fabricated)
        self.queries = []

    def count(self, query):
        self.queries.append(query)
        if "information_schema.COLUMNS" in query:
            if "'sv_maxunlag'" in query:
                return 1 if self.unlag_column else 0
            if "'frame_gap'" in query:
                return 1 if self.gap_column else 0
            return self.columns
        if "MAX(schema_version)" in query:
            return self.schema
        if "(tgt_dead IS NULL) <> (hitgroup IS NULL)" in query:
            return self.mismatched
        if "rw_flags IS NOT NULL" in query:
            return self.fabricated
        if "frame_gap IS NOT NULL" in query:
            return self.gap_fabricated
        if "sv_maxunlag IS NULL" in query:
            return self.no_unlag
        if "tgt_dead IS NOT NULL" in query:
            return self.targeted
        if "FROM ktp_shot_events" in query:
            return self.rows
        return 0


def _s26(db):
    return assertions.check_shot_hitgroup_and_rewind(db, match_id="1789521063-TEST", half=1)


def test_schema26_bot_half_passes_and_is_scoped():
    db = Schema26Db()
    v = _s26(db)
    assert v["status"] == "ok", v
    assert "hitgroup on all 120" in v["detail"]
    scoped = [q for q in db.queries if "information_schema" not in q]
    assert scoped and all("match_id = '1789521063-TEST' AND half = 1" in q for q in scoped)


def test_schema26_hitgroup_must_track_target_state():
    v = _s26(Schema26Db(mismatched=3))
    assert v["status"] == "pipeline" and "3 shot row(s) carry hitgroup" in v["detail"]


def test_schema26_a_bot_rewind_value_is_fabricated():
    """The negative control: a fakeclient never reaches SV_SetupMove."""
    v = _s26(Schema26Db(fabricated=1))
    assert v["status"] == "pipeline" and "fabricated" in v["detail"]


def test_schema26_a_bot_frame_gap_is_fabricated():
    """frame_gap rides the rewind record, so it shares the negative control."""
    v = _s26(Schema26Db(gap_fabricated=2))
    assert v["status"] == "pipeline" and "2 bot shot row(s) carry a frame gap" in v["detail"]
    # A lane before migration 058 has no column, so that leg is not asked.
    assert _s26(Schema26Db(gap_fabricated=2, gap_column=False))["status"] == "ok"


def test_schema26_manifest_must_carry_sv_maxunlag():
    v = _s26(Schema26Db(no_unlag=1))
    assert v["status"] == "pipeline" and "sv_maxunlag" in v["detail"]
    # Without the column (an older migration set) the manifest leg is not asked.
    assert _s26(Schema26Db(no_unlag=1, unlag_column=False))["status"] == "ok"


def test_schema26_is_not_exercised_before_its_migration_or_producer():
    v = _s26(Schema26Db(columns=3))
    assert v["status"] == "not_exercised" and "migrate_041" in v["detail"]
    v = _s26(Schema26Db(schema=25, fabricated=5))
    assert v["status"] == "not_exercised" and "schema 25" in v["detail"]
    assert _s26(Schema26Db(rows=0))["status"] == "not_exercised"
    assert assertions.check_shot_hitgroup_and_rewind(
        Schema26Db(), match_id=None, half=None)["status"] == "not_exercised"


def test_schema26_without_shot_detail_says_hitgroup_was_not_exercised():
    v = _s26(Schema26Db(targeted=0))
    assert v["status"] == "ok" and "not exercised" in v["detail"]


def test_the_capture_health_type_lists_are_the_analytics_lists():
    """One list, one edit.

    `check_capture_health` used to re-list both the required and the
    required|optional event types inline. When KTPAMXX #142 added the `move`
    health row, `CAPTURE_EVENT_TYPES_OPTIONAL` was updated and this copy was
    not: `capture_health`, `diagnostic_capture_health`,
    `capture_context_isolation` and a v5 report authorization all failed on
    2026-09-29, over a stream that was working.

    Asserting the derived SQL rather than the constant, because the SQL string
    is what the query actually runs -- a constant that agrees while the f-string
    interpolates something else would pass this test and still fail Lane B.
    """
    required = set(analytics.CAPTURE_EVENT_TYPES)
    known = required | set(analytics.CAPTURE_EVENT_TYPES_OPTIONAL)

    def parsed(sql_list):
        return {t.strip().strip("'") for t in sql_list.split(",")}

    assert parsed(assertions._REQUIRED_HEALTH_TYPES_SQL) == required
    assert parsed(assertions._KNOWN_HEALTH_TYPES_SQL) == known
    # The optional half is what rots, so name it: a stream added to analytics
    # and not here is exactly the 2026-09-29 defect.
    assert "aim_vis" in parsed(assertions._KNOWN_HEALTH_TYPES_SQL)
    # Control: the two lists are genuinely different, so an accidental
    # required == known would not satisfy both assertions above.
    assert required < known


# -- prefix families (the 27 voice commands) --------------------------------


def test_prefix_carried_queries_the_family_not_one_code():
    db = TaggedCountDb("voice_")
    v = assertions.check_carried(db, "voice_", emitted=3, table=_PA,
                                 other_table=_PPA, prefix=True)
    # FakeDb answers PlayerActions queries with pa=0, so the verdict is
    # pipeline -- what this test pins is the query shape.
    assert v["status"] == "pipeline"
    assert any("LIKE 'voice\\_%'" in q for q in db.queries)
    assert not any("a.code = 'voice_'" in q for q in db.queries)


def test_prefix_carried_ok_and_not_exercised():
    assert assertions.check_carried(FakeDb(pa=3), "voice_", emitted=3, table=_PA,
                                    other_table=_PPA, prefix=True)["status"] == "ok"
    assert assertions.check_carried(FakeDb(), "voice_", emitted=0, table=_PA,
                                    other_table=_PPA, prefix=True)["status"] == "not_exercised"
