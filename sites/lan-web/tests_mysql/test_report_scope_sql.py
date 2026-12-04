"""The held list against the table 0033 creates: a staff decision and a batch
hold for the same match sit side by side, and a rebuild rewrites only the
batch's own."""
import datetime as dt
import sys
from pathlib import Path

import pytest

from app import db, match_reports
from mysql_helpers import EDITION, rows

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_lan_reports as batch  # noqa: E402

DAY = dt.date(2027, 7, 31)


@pytest.fixture(autouse=True)
def empty():
    db.execute("DELETE FROM lan_report_scope")
    yield
    db.execute("DELETE FROM lan_report_scope")


def _write(built, exclude=(), include=()):
    db.execute_all(batch.scope_statements(EDITION, DAY, built, exclude, include))


def test_holds_and_decisions_round_trip_and_a_rebuild_keeps_staff_rows():
    _write({"held": [{"match_key": "m-crash", "reason": "unfinished", "detail": "a half has no end time"},
                     {"match_key": "m-out", "reason": "excluded", "detail": "held by staff"}]},
           exclude=["m-out"], include=["m-show"])
    assert batch.staff_scope(EDITION) == ({"m-out"}, {"m-show"})
    assert [h["match_key"] for h in match_reports.held(EDITION)] == ["m-crash", "m-out"]
    # the next build finds nothing unfinished: its own hold goes, staff rows stay
    _write({"held": [{"match_key": "m-out", "reason": "excluded", "detail": "held by staff"}]})
    assert [h["match_key"] for h in match_reports.held(EDITION)] == ["m-out"]
    assert batch.staff_scope(EDITION) == ({"m-out"}, {"m-show"})
    # --include reverses the earlier --exclude in place
    _write({"held": []}, include=["m-out"])
    assert batch.staff_scope(EDITION) == (set(), {"m-out", "m-show"})
    assert len(rows("SELECT * FROM lan_report_scope")) == 2
