"""`FINISHED` in `scripts/hlstatsx-ingest-monitor.py` must mean the match's end ARRIVED.

The two checks it scopes compare ktp_match_stats against the events, and kills reach
ktp_match_stats only when KTP_MATCH_END is aggregated. A half closed any other way --
KTP_HALF_END with the end line lost, or the daemon expiring an idle match, which writes
`end_status = 'expired'` and an end_time -- has an end_time and no aggregate, so keying
on end_time alone reports a "summary is SHORT" whose real cause is a lost end.

The predicate is evaluated for real, in SQLite: only `NOW() - INTERVAL n MINUTE` is
rewritten, so the HAVING clause under test is the script's own text.
"""

from __future__ import annotations

import importlib.util
import re
import sqlite3
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "hlstatsx-ingest-monitor.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("ingest_monitor_finished", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("paramiko", types.ModuleType("paramiko"))
    spec.loader.exec_module(m)
    return m


def finished_ids(mod, rows):
    """match_ids the script's FINISHED predicate selects from `rows`.

    rows: (match_id, half, minutes since end or None, end_status or None).
    """
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE ktp_matches (match_id TEXT, half INT, end_time TEXT, end_status TEXT)")
    for mid, half, ago, status in rows:
        end = None if ago is None else db.execute(
            "SELECT datetime('now', ?)", (f"-{ago} minutes",)).fetchone()[0]
        db.execute("INSERT INTO ktp_matches VALUES (?, ?, ?, ?)", (mid, half, end, status))
    pred = mod.FINISHED.format(settle=mod.SETTLE_MINUTES, single=mod.SINGLE_HALF_SETTLE_MINUTES)
    pred = re.sub(r"NOW\(\) - INTERVAL (\d+) MINUTE", r"datetime('now', '-\1 minutes')", pred)
    assert "NOW()" not in pred and "INTERVAL" not in pred, "a MySQL-ism was left untranslated"
    got = db.execute(f"SELECT DISTINCT m.match_id FROM ktp_matches m WHERE {pred}").fetchall()
    return {r[0] for r in got}


def test_a_completed_match_is_finished(mod):
    rows = [("done", 1, 60, "completed"), ("done", 2, 20, "completed")]
    assert finished_ids(mod, rows) == {"done"}


@pytest.mark.parametrize("status", ["cancelled", "forcereset", "abandoned_2nd_half", "test"])
def test_any_arrived_end_is_finished(mod, status):
    """Every KTP_MATCH_END kind is aggregated, so every kind is comparable."""
    rows = [("m", 1, 60, status), ("m", 2, 20, status)]
    assert finished_ids(mod, rows) == {"m"}


def test_an_expired_match_is_not_finished(mod):
    """The daemon closed h2 at idle expiry; h1 ended by KTP_HALF_END and was never stamped."""
    rows = [("exp", 1, 60, None), ("exp", 2, 20, "expired")]
    assert finished_ids(mod, rows) == set()


def test_a_lost_match_end_is_not_finished(mod):
    """Both halves closed by KTP_HALF_END; KTP_MATCH_END never arrived."""
    rows = [("lost", 1, 60, None), ("lost", 2, 20, None)]
    assert finished_ids(mod, rows) == set()


def test_an_expired_row_beside_an_arrived_end_is_not_finished(mod):
    """One row still expired means part of the match was never aggregated by its end."""
    rows = [("mix", 1, 60, "expired"), ("mix", 2, 20, "completed")]
    assert finished_ids(mod, rows) == set()


def test_a_revived_match_that_then_ended_is_finished(mod):
    """A wrong expiry is revived (status back to NULL) and the real end overwrites every row."""
    rows = [("rev", 1, 60, "completed"), ("rev", 2, 20, "completed")]
    assert finished_ids(mod, rows) == {"rev"}


def test_the_existing_conditions_still_hold(mod):
    rows = [
        ("open", 1, 60, None), ("open", 2, None, None),              # h2 still live
        ("fresh", 1, 60, "completed"), ("fresh", 2, 1, "completed"),  # not settled
        ("h1only", 1, 20, "abandoned"),                               # inside the single-half settle
        ("h1old", 1, 120, "abandoned"),                               # past it
    ]
    assert finished_ids(mod, rows) == {"h1old"}


def test_one_selection_carries_every_case(mod):
    """Positive and negative controls in one table, so a predicate that selects all or nothing fails."""
    rows = [("done", 1, 60, "completed"), ("done", 2, 20, "completed"),
            ("exp", 1, 60, None), ("exp", 2, 20, "expired"),
            ("lost", 1, 60, None), ("lost", 2, 20, None)]
    assert finished_ids(mod, rows) == {"done"}
