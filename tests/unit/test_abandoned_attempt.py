"""Which rows an abandoned attempt owns, and how a query is kept off them."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from scripts import abandoned_attempt as canonical
from scripts.match_analytics import read_query

REPO = Path(__file__).resolve().parents[2]
ANALYTICS = REPO / "sql" / "analytics"
WINDOWS = [(1000, 2000)]
LITERAL = "'1.3-1-NY1'"
# Read by the report and able to hold both attempts' rows, but not rewritten:
# settings are a declared state, health rows are replaced in place by the replay,
# and ktp_match_stats carries no clock.
NOT_REWRITTEN = {"ktp_client_settings", "ktp_capture_health", "ktp_match_stats",
                 "ktp_matches", "ktp_flag_positions", "hlstats_Actions"}


@pytest.fixture(scope="module")
def export():
    spec = importlib.util.spec_from_file_location(
        "_ktp_stats_export_abandoned", REPO / "scripts" / "ktp-stats-export.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def half(start, created):
    return {"start_epoch": start, "created_epoch": created}


@pytest.mark.parametrize("halves,expected", [
    # An ordinary match: the two clocks differ by seconds.
    ([half(1000, 1004), half(2400, 2396)], []),
    ([half(1030, 1000)], []),
    # Half 1 replayed, before and after half 2 is played.
    ([half(3000, 1000)], [(990, 3000)]),
    ([half(3000, 1000), half(4400, 4400)], [(990, 3000)]),
    # Half 2 alone replayed: half 1 is untouched.
    ([half(1000, 1000), half(5000, 2400)], [(2390, 5000)]),
    # Both replayed: half 2's window must not reach half 1's replay at 5000.
    ([half(5000, 1000), half(6400, 2400)], [(990, 5000), (2390, 5000)]),
    # A dump with no receipt clock cannot tell.
    ([half(3000, None)], []),
])
def test_windows(export, halves, expected):
    assert canonical.abandoned_windows(halves) == expected
    assert export.abandoned_windows(halves) == expected


def test_a_match_with_no_replay_runs_its_query_unchanged(export):
    sql = "SELECT 1 FROM hlstats_Events_Frags"
    assert canonical.without_abandoned(sql, LITERAL, [], "db") is sql
    assert export.without_abandoned(sql, LITERAL, [], "db") is sql


def _tables(sql: str) -> set[str]:
    return set(re.findall(r"(?i)\b(?:FROM|JOIN)\s+((?:hlstats|ktp)_\w+)",
                          re.sub(r"--[^\n]*", "", sql)))


@pytest.mark.parametrize("path", sorted(ANALYTICS.glob("*.sql")), ids=lambda p: p.stem)
def test_every_event_table_a_report_query_names_is_rewritten(path):
    sql = read_query(path.name, "1.3-1-NY1")
    got = canonical.without_abandoned(sql, LITERAL, WINDOWS, "db")
    defined = set(re.findall(r"^(?:WITH )?(\w+) AS \(SELECT", got, re.MULTILINE))
    missed = _tables(sql) - NOT_REWRITTEN - defined
    assert not missed, f"{path.name} reads {missed} with the abandoned rows in"
    assert "FORCE INDEX" not in got or got == sql
    assert got.count("WITH ") <= 1


def test_a_recursive_statement_is_refused_rather_than_read_wrong():
    with pytest.raises(ValueError):
        canonical.without_abandoned(
            "WITH RECURSIVE n AS (SELECT 1) SELECT * FROM hlstats_Events_Frags",
            LITERAL, WINDOWS, "db")


def test_the_exporter_rewrites_every_event_table_it_names(export):
    sent = []

    class Db:
        def json_rows(self, sql):
            sent.append(sql)
            return []

    for read in (export.fetch_players, export.fetch_life_sides, export.fetch_box_score,
                 export.fetch_scoreboard_totals, export.fetch_objective_points):
        read(Db(), "1.3-1-NY1")
    assert set(export.EVENT_CLOCKS.items()) <= set(canonical.EVENT_CLOCKS.items())
    seen = set()
    for sql in sent:
        got = export.without_abandoned(sql, LITERAL, WINDOWS, "db")
        defined = set(re.findall(r"^(?:WITH )?(\w+) AS \(SELECT", got, re.MULTILINE))
        named = _tables(sql) - NOT_REWRITTEN - {"hlstats_PlayerUniqueIds"}
        assert named == defined & named
        seen |= named
        # The view itself names the match, so no read can scan a stock table.
        for view in defined:
            assert re.search(rf"FROM db\.{view}( p)? WHERE (p\.)?match_id = ", got)
    assert seen == set(export.EVENT_CLOCKS) | {"ktp_match_players"}


def test_the_exporter_reads_a_replayed_match_through_the_rewrite(export):
    sent = []

    class Db:
        def json_rows(self, sql):
            sent.append(sql)
            if "created_epoch" in sql:
                return [half(3000, 1000)]
            return []

    export.build_match(Db(), {"gameMatchId": "1.3-1-NY1"}, True)
    assert sent[1].startswith("WITH ktp_match_players AS")
