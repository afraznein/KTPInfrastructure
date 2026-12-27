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
    db.execute_all(batch.scope_statements(EDITION, DAY, {"reports": [], **built}, exclude, include))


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


def test_the_leaderboard_reads_only_official_released_reports():
    """0036's columns through the real query: an included showmatch is stored
    as not official and the board's read leaves it out."""
    import json

    from app import report_stats
    for t in ("lan_match_reports", "lan_report_batches"):
        db.execute(f"DELETE FROM {t}")
    try:
        db.execute("INSERT INTO lan_report_batches (edition, day, matches, released_at, released_by) "
                   "VALUES (%s,%s,2,CURRENT_TIMESTAMP,'staff')", (EDITION, DAY))
        for key, official in (("m-official", 1), ("m-show", 0)):
            db.execute(
                "INSERT INTO lan_match_reports (match_key, edition, day, map_name, team_a, team_b, "
                "contract_version, payload, payload_sha256, official, player_ids) "
                "VALUES (%s,%s,%s,'dod_anzio','A','B','1.3.0',%s,%s,%s,%s)",
                (key, EDITION, DAY, json.dumps({"players": [], "teams": []}), "0" * 64, official,
                 json.dumps({"Ash": 41})))
        got = report_stats.rows(EDITION, staff=True, published=False)
        assert [r["match_key"] for r in got] == ["m-official"]
        assert report_stats._json(got[0]["player_ids"]) == {"Ash": 41}
    finally:
        for t in ("lan_match_reports", "lan_report_batches"):
            db.execute(f"DELETE FROM {t}")


def test_the_result_log_and_an_untied_reports_note_fit_the_schema(client):
    db.execute("DELETE FROM lan_result_audit")
    db.execute("INSERT INTO lan_result_audit (edition, scope, ref, action, prev_status, new_status) "
               "VALUES (%s,'schedule','7','report','pending','final')", (EDITION,))
    try:
        [entry] = batch.fixtures(EDITION)["results"][("schedule", "7")]
        assert len(batch._became_final([entry])) == 1
    finally:
        db.execute("DELETE FROM lan_result_audit")
    built = {"reports": [{"match_key": "m-twice", "unlinked": "x" * 300}], "held": []}
    db.execute_all(batch.scope_statements(EDITION, DAY, built))
    [note] = rows("SELECT decision, reason, detail FROM lan_report_scope WHERE match_key='m-twice'")
    assert (note["decision"], note["reason"], len(note["detail"])) == ("unlinked", "met_twice", 200)
    assert batch.held_matches(EDITION) == []
