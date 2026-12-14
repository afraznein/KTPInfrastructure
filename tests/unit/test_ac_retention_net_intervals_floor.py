"""ktp-ac-retention.sh sweep 5: the floor that stops a nightly re-read of blanked rows.

No index covers the twelve `*_name` columns of ktp_net_intervals, so the unbounded sweep
range-scans `idx_ts` over every row past the horizon and re-checks names it already set to
NULL: 21,975 rows / 1.0 s on 2026-12-06, 59,200 / 1.7 s on 2026-12-13 (slow log on the data
server), growing by about a day of intervals each night. With a lower bound on `ts`,
EXPLAIN of the SELECT form is `range` on `idx_ts` over about two days of rows.

After a completed sweep the script writes `NOW() - (horizon + 1) days`, read before the
sweep, to NET_INTERVALS_FLOOR; the next run adds `ts >= floor`. Missing, unreadable, or
NET_INTERVALS_FULL_SWEEP=1 all mean the old unbounded sweep.

⛔ Not proven here: the planner half. That is the EXPLAIN on the host. This proves the
control flow under the sibling module's sqlite-backed fake mysql.
"""
import sqlite3

from tests.unit.test_ac_retention_net_identity import (INTERVAL_NAME_COLUMNS, SCRIPT,
                                                       run_script)

ALL = {c: "Name_%s" % c for c in INTERVAL_NAME_COLUMNS}
INTERVALS = [
    ("-200 days", 210.0, 3, ALL),
    ("-120 days", 95.0, 5, {"latency_worst_name": "BelowFloor"}),
    ("-95 days", 80.0, 7, {"latency_worst_name": "AboveFloor"}),
    ("-91 days", 70.0, 2, {"interp_diff_worst_name": "JustPast"}),
    ("-89 days", 60.0, 1, {"latency_worst_name": "JustInside"}),
]


def _floor(tmp_path):
    return tmp_path / "state" / "net-intervals-floor"


def _write_floor(tmp_path, text):
    _floor(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    _floor(tmp_path).write_text(text, encoding="utf-8", newline="\n")


def _sqlite_now(offset):
    conn = sqlite3.connect(":memory:")
    v = conn.execute("SELECT datetime('now', ?)", (offset,)).fetchone()[0]
    conn.close()
    return v


def _names(r):
    conn = sqlite3.connect(r.db)
    rows = conn.execute("SELECT latency_worst_name, interp_diff_worst_name"
                        " FROM ktp_net_intervals ORDER BY ts").fetchall()
    conn.close()
    return rows


def _interval_updates(r):
    return [s for s in r.sql.split("@@") if "UPDATE ktp_net_intervals" in s]


def run(tmp_path, **kw):
    return run_script(tmp_path, intervals=INTERVALS, **kw)


def test_a_completed_sweep_writes_the_next_floor(tmp_path):
    r = run(tmp_path)
    assert r.rc == 0, r.err
    floor = _floor(tmp_path).read_text(encoding="utf-8").strip()
    # One day wider than the 90-day horizon, so consecutive ranges overlap.
    assert floor[:10] == _sqlite_now("-91 days")[:10]


def test_the_floor_bounds_the_update(tmp_path):
    _write_floor(tmp_path, _sqlite_now("-100 days") + "\n")
    r = run(tmp_path)
    assert r.rc == 0, r.err
    ups = _interval_updates(r)
    assert ups and all("ts >= '" in s for s in ups)
    # Below the floor nothing is touched: that is the whole saving, and the trade the
    # header names (a late insert below the floor needs NET_INTERVALS_FULL_SWEEP=1).
    assert _names(r) == [
        (ALL["latency_worst_name"], ALL["interp_diff_worst_name"]),
        ("BelowFloor", None), (None, None), (None, None), ("JustInside", None)]
    assert "net_intervals identity blanked 2 row(s)" in r.out


def test_a_second_run_is_bounded_by_the_first(tmp_path):
    r = run(tmp_path, runs=2)
    assert r.rc == 0, r.err
    ups = _interval_updates(r)
    assert "ts >= '" not in ups[0]
    assert "ts >= '" in ups[-1]
    assert "net_intervals identity blanked 0 row(s)" in r.out


def test_full_sweep_ignores_the_floor(tmp_path):
    _write_floor(tmp_path, _sqlite_now("-100 days") + "\n")
    r = run(tmp_path, env={"NET_INTERVALS_FULL_SWEEP": "1"})
    assert r.rc == 0, r.err
    assert all("ts >= '" not in s for s in _interval_updates(r))
    assert _names(r)[:2] == [(None, None), (None, None)]


def test_an_unreadable_floor_means_a_full_sweep(tmp_path):
    _write_floor(tmp_path, "2026-01-01' OR '1'='1\n")
    r = run(tmp_path)
    assert r.rc == 0, r.err
    assert "ignoring unreadable floor" in r.err
    assert all("ts >= '" not in s and "OR '1'" not in s for s in _interval_updates(r))
    assert _names(r)[:2] == [(None, None), (None, None)]


def test_a_dry_run_writes_no_floor_and_counts_within_it(tmp_path):
    floor = _sqlite_now("-100 days")
    _write_floor(tmp_path, floor + "\n")
    r = run(tmp_path, env={"DRY_RUN": "1"})
    assert r.rc == 0, r.err
    assert "DRY_RUN: net_intervals identities past 90d: 2" in r.out
    assert _floor(tmp_path).read_text(encoding="utf-8") == floor + "\n"


def test_no_floor_after_a_dry_run(tmp_path):
    r = run(tmp_path, env={"DRY_RUN": "1"})
    assert r.rc == 0, r.err
    assert not _floor(tmp_path).exists()


def test_no_floor_when_identity_blanking_is_off(tmp_path):
    r = run(tmp_path, env={"NET_IDENTITY_RETENTION_DAYS": "0"})
    assert r.rc == 0, r.err
    assert not _floor(tmp_path).exists()


def test_a_failed_sweep_writes_no_floor(tmp_path):
    text = SCRIPT.read_text(encoding="utf-8")
    broken = text.replace('"UPDATE ktp_net_intervals SET', '"UPDATE ktp_no_such_table SET')
    assert broken != text
    r = run(tmp_path, script_text=broken)
    assert r.rc != 0
    assert not _floor(tmp_path).exists()
