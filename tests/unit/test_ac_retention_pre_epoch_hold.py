"""ktp-ac-retention.sh: the weapon sweeps skip when no row is old enough to delete.

The ruled weapon hold is 36500 days, so `NOW() - INTERVAL 36500 DAY` lands in 1927. The
column is a TIMESTAMP, which cannot hold a pre-1970 value, so MySQL cannot range-scan
`idx_ingested` with that constant and reads the whole table instead: EXPLAIN on the data
server shows `type=ALL` over ~10.2 M rows for ktp_ac_weapon_switches, ~25 s a night, for
0 rows deleted. With a 365-day horizon the same EXPLAIN is `range` over 1 row.

The fix asks `MIN(ingested_at)` first (read off the index, "Select tables optimized away")
and runs the DELETE only when some row is older than the cutoff. That keeps the ruled hold
exactly: a row that is old enough is still deleted, in the same LIMIT batches.

⛔ What this does NOT prove: anything about MySQL's planner. The planner half is the EXPLAIN
quoted above, read on the host. This proves the script's control flow under the sibling
module's sqlite-backed fake mysql.
"""
import sqlite3

from tests.unit.test_ac_retention_net_identity import SCRIPT, run_script

GATE = 'if has_rows_older_than "$t" ingested_at "${WEAPON_RETENTION_DAYS}"; then'


def _weapon_rows(*offsets):
    def seed(db):
        conn = sqlite3.connect(db)
        for t in ("ktp_ac_weapon_hits", "ktp_ac_weapon_switches"):
            for off in offsets:
                conn.execute("INSERT INTO %s (ingested_at) VALUES (datetime('now', ?))" % t,
                             (off,))
        conn.commit()
        conn.close()
    return seed


def _remaining(r, table):
    conn = sqlite3.connect(r.db)
    n = conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
    conn.close()
    return n


def _weapon_deletes(r):
    return [s for s in r.sql.split("@@") if "DELETE FROM ktp_ac_weapon" in s]


def test_the_ruled_hold_sends_no_weapon_delete(tmp_path):
    r = run_script(tmp_path, extra_seed=_weapon_rows("-10 days", "-200 days"))
    assert r.rc == 0, r.err
    assert _weapon_deletes(r) == []
    assert "weapon_switches hold: no row older than 36500d" in r.out
    assert _remaining(r, "ktp_ac_weapon_hits") == 2
    assert "ac-retention: done" in r.out


def test_rows_past_a_short_horizon_are_still_deleted(tmp_path):
    """Non-vacuity: the gate must open when a row is old enough, or it is just an off switch."""
    r = run_script(tmp_path, env={"WEAPON_RETENTION_DAYS": "365"},
                   extra_seed=_weapon_rows("-10 days", "-400 days", "-500 days"))
    assert r.rc == 0, r.err
    assert len(_weapon_deletes(r)) == 2
    assert _remaining(r, "ktp_ac_weapon_hits") == 1
    assert _remaining(r, "ktp_ac_weapon_switches") == 1
    assert "weapon_hits deleted 2 row(s)" in r.out


def test_an_empty_table_is_skipped(tmp_path):
    r = run_script(tmp_path, env={"WEAPON_RETENTION_DAYS": "365"})
    assert r.rc == 0, r.err
    assert _weapon_deletes(r) == []


def test_a_dry_run_on_the_hold_counts_nothing(tmp_path):
    """The DRY_RUN COUNT(*) has the same predicate, so it would scan the same table."""
    r = run_script(tmp_path, env={"DRY_RUN": "1"}, extra_seed=_weapon_rows("-10 days"))
    assert r.rc == 0, r.err
    assert not [s for s in r.sql.split("@@") if "COUNT(*) FROM ktp_ac_weapon" in s]
    assert "weapon_hits rows past 36500d: 0 (hold: nothing old enough)" in r.out


def test_a_dry_run_past_a_short_horizon_still_counts(tmp_path):
    r = run_script(tmp_path, env={"DRY_RUN": "1", "WEAPON_RETENTION_DAYS": "365"},
                   extra_seed=_weapon_rows("-10 days", "-400 days"))
    assert r.rc == 0, r.err
    assert "DRY_RUN: weapon_hits rows past 365d: 1" in r.out
    assert _remaining(r, "ktp_ac_weapon_hits") == 2


def test_mutation_without_the_gate_the_delete_is_sent(tmp_path):
    """Shows the first test can fail: drop the gate and the full-scan DELETE goes out again."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count(GATE) == 2
    mutated = text.replace(GATE, "if true; then")
    r = run_script(tmp_path, script_text=mutated, extra_seed=_weapon_rows("-10 days"))
    assert r.rc == 0, r.err
    assert len(_weapon_deletes(r)) == 2
