"""ktp-ac-retention.sh sweep 7: opt-in connection telemetry, deleted past 90 days.

KTPAntiCheat migration 136 created `ktp_ac_conn_telemetry_sessions` and `_samples`, kept
"until revoked". Migration 165 adds `server_now_utc` (the API's clock when the bundle arrived)
and an index on it, and this sweep deletes both tables' rows past CONN_TELEMETRY_RETENTION_DAYS.

What the tests pin, each against the shipped script under the shared fake mysql:

- The age is `server_now_utc`, not `ingested_at`: a recompute deletes and re-inserts the row,
  which resets `ingested_at`, and must not restart the clock.
- A row from before 165 (NULL `server_now_utc`) still ages out, by `ingested_at`.
- Samples go before their sessions, so no sample is ever left without the session row that is
  the only way to reach it.
- Until 165 is applied the sweep is skipped and the run still finishes with rc 0.
- 0 keeps everything, like NET_IDENTITY_RETENTION_DAYS.

⛔ The fake runs sqlite, so this proves the statements' logic, not that MySQL parses them or
uses idx_ct_server_now.
"""
import sqlite3

from tests.unit.test_ac_retention_net_identity import SCRIPT, pytestmark, run_script

__all__ = ["pytestmark"]

SESSIONS = "ktp_ac_conn_telemetry_sessions"
SAMPLES = "ktp_ac_conn_telemetry_samples"

# (session_id, server_now_utc offset or None, ingested_at offset, expected to survive)
ROWS = [
    (1, "-200 days", "-200 days", False),
    (2, "-91 days", "-91 days", False),
    (3, "-89 days", "-89 days", True),
    (4, "-1 days", "-1 days", True),
    # Recomputed yesterday: ingested_at is fresh, the upload was long ago. server_now wins.
    (5, "-120 days", "-1 days", False),
    # The mirror: a fresh upload with an old ingested_at (cannot happen live, but it proves
    # ingested_at is not consulted when server_now_utc is set).
    (6, "-10 days", "-200 days", True),
    # Pre-165 rows: no server_now_utc, aged by ingested_at.
    (7, None, "-120 days", False),
    (8, None, "-10 days", True),
]
SAMPLES_PER_SESSION = 3
DOOMED = [r[0] for r in ROWS if not r[3]]
KEPT = [r[0] for r in ROWS if r[3]]


def seed(db, with_clock_column=True):
    conn = sqlite3.connect(db)
    clock = ", server_now_utc TEXT" if with_clock_column else ""
    conn.execute("CREATE TABLE %s (session_id INTEGER, steam_id TEXT, ingested_at TEXT%s)"
                 % (SESSIONS, clock))
    conn.execute("CREATE TABLE %s (session_id INTEGER, bucket_utc TEXT, udp_in_errors INT)" % SAMPLES)
    for sid, server_now, ingested, _ in ROWS:
        if with_clock_column:
            conn.execute("INSERT INTO %s VALUES (?, 'STEAM_0:1:1', datetime('now', ?),"
                         " CASE WHEN ? IS NULL THEN NULL ELSE datetime('now', ?) END)" % SESSIONS,
                         (sid, ingested, server_now, server_now))
        else:
            conn.execute("INSERT INTO %s VALUES (?, 'STEAM_0:1:1', datetime('now', ?))" % SESSIONS,
                         (sid, ingested))
        for i in range(SAMPLES_PER_SESSION):
            conn.execute("INSERT INTO %s VALUES (?, datetime('now', ?, '+%d seconds'), 0)"
                         % (SAMPLES, 10 * i), (sid, ingested))
    conn.commit()
    conn.close()


def seed_pre_165(db):
    seed(db, with_clock_column=False)


def sessions(db):
    conn = sqlite3.connect(db)
    rows = sorted(r[0] for r in conn.execute("SELECT session_id FROM %s" % SESSIONS))
    conn.close()
    return rows


def sample_sessions(db):
    conn = sqlite3.connect(db)
    rows = sorted({r[0] for r in conn.execute("SELECT session_id FROM %s" % SAMPLES)})
    conn.close()
    return rows


def orphans(db):
    conn = sqlite3.connect(db)
    n = conn.execute("SELECT COUNT(*) FROM %s s WHERE NOT EXISTS (SELECT 1 FROM %s h"
                     " WHERE h.session_id = s.session_id)" % (SAMPLES, SESSIONS)).fetchone()[0]
    conn.close()
    return n


def run(tmp_path, **kw):
    return run_script(tmp_path, extra_seed=seed, **kw)


# -- before migration 165: skipped, never a failed run --

def test_absent_tables_are_skipped_and_the_run_still_finishes(tmp_path):
    r = run_script(tmp_path)
    assert r.rc == 0, r.err
    assert "conn_telemetry sweep skipped (server_now_utc absent" in r.out
    assert "ac-retention: done" in r.out
    assert "DELETE FROM %s" % SESSIONS not in r.sql


def test_tables_without_the_165_column_are_skipped_and_untouched(tmp_path):
    r = run_script(tmp_path, extra_seed=seed_pre_165)
    assert r.rc == 0, r.err
    assert "conn_telemetry sweep skipped (server_now_utc absent" in r.out
    assert "ac-retention: done" in r.out
    assert sessions(r.db) == [r_[0] for r_ in ROWS]


def test_dry_run_reports_the_skip_too(tmp_path):
    r = run_script(tmp_path, env={"DRY_RUN": "1"})
    assert r.rc == 0, r.err
    assert "DRY_RUN: conn_telemetry sweep skipped (server_now_utc absent" in r.out


# -- the sweep --

def test_rows_past_the_horizon_go_and_recent_ones_stay(tmp_path):
    r = run(tmp_path)
    assert r.rc == 0, r.err
    assert sessions(r.db) == KEPT
    assert sample_sessions(r.db) == KEPT
    assert orphans(r.db) == 0


def test_the_counts_are_reported_per_table(tmp_path):
    r = run(tmp_path)
    assert "ac-retention: conn_telemetry samples deleted %d row(s)" % (len(DOOMED) * SAMPLES_PER_SESSION) in r.out
    assert "ac-retention: conn_telemetry sessions deleted %d row(s)" % len(DOOMED) in r.out


def test_the_cutoff_is_read_once_as_a_literal(tmp_path):
    """Both passes must describe the same rows; a live NOW() in either would let them drift."""
    r = run(tmp_path)
    deletes = [s for s in r.sql.split("@@") if "DELETE FROM ktp_ac_conn_telemetry" in s]
    assert deletes
    for s in deletes:
        assert "NOW()" not in s and "UTC_TIMESTAMP()" not in s, s


def test_a_second_run_deletes_nothing(tmp_path):
    r = run(tmp_path, runs=2)
    assert "ac-retention: conn_telemetry samples deleted 0 row(s)" in r.out
    assert "ac-retention: conn_telemetry sessions deleted 0 row(s)" in r.out
    assert sessions(r.db) == KEPT


def test_the_sweep_finishes_past_the_first_batch(tmp_path):
    r = run(tmp_path, env={"BATCH_SIZE": "2"})
    assert r.rc == 0, r.err
    assert sessions(r.db) == KEPT
    assert orphans(r.db) == 0
    assert r.sql.count("DELETE FROM %s WHERE" % SESSIONS) >= 2


def test_zero_days_keeps_everything(tmp_path):
    r = run(tmp_path, env={"CONN_TELEMETRY_RETENTION_DAYS": "0"})
    assert r.rc == 0, r.err
    assert "conn_telemetry sweep is off (CONN_TELEMETRY_RETENTION_DAYS=0)" in r.out
    assert sessions(r.db) == [r_[0] for r_ in ROWS]
    assert "DELETE FROM ktp_ac_conn_telemetry" not in r.sql


def test_a_non_integer_horizon_refuses_before_any_sweep(tmp_path):
    r = run(tmp_path, env={"CONN_TELEMETRY_RETENTION_DAYS": "90d"})
    assert r.rc == 2
    assert "CONN_TELEMETRY_RETENTION_DAYS='90d' is not an integer" in r.err
    assert sessions(r.db) == [r_[0] for r_ in ROWS]


def test_dry_run_counts_and_deletes_nothing(tmp_path):
    r = run(tmp_path, env={"DRY_RUN": "1"})
    assert r.rc == 0, r.err
    assert "DRY_RUN: conn_telemetry sessions past 90d: %d" % len(DOOMED) in r.out
    assert "DRY_RUN: conn_telemetry samples past 90d: %d" % (len(DOOMED) * SAMPLES_PER_SESSION) in r.out
    assert "DELETE FROM" not in r.sql
    assert sessions(r.db) == [r_[0] for r_ in ROWS]


# -- mutations: each breaks the shipped sweep and shows a test above can fail --

def _mutate(old, new):
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count(old) == 1, "mutation anchor is not unique: %r" % old
    return text.replace(old, new)


SAMPLES_CALL = ('        batched_write "conn_telemetry samples" \\\n'
                '            "DELETE FROM ${CT_SAMPLES} WHERE session_id IN (SELECT session_id FROM ${CT_SESSIONS} WHERE ${ct_where})" deleted\n')
SESSIONS_CALL = ('        batched_write "conn_telemetry sessions" \\\n'
                 '            "DELETE FROM ${CT_SESSIONS} WHERE ${ct_where}" deleted\n')


def test_mutation_sessions_first_orphans_the_samples(tmp_path):
    r = run(tmp_path, script_text=_mutate(SAMPLES_CALL + SESSIONS_CALL, SESSIONS_CALL + SAMPLES_CALL))
    assert sessions(r.db) == KEPT
    assert orphans(r.db) == len(DOOMED) * SAMPLES_PER_SESSION


def test_mutation_without_the_null_leg_keeps_pre_165_rows_forever(tmp_path):
    r = run(tmp_path, script_text=_mutate(
        """echo "server_now_utc < '${utc_cutoff}' OR (server_now_utc IS NULL AND ingested_at < '${db_cutoff}')\"""",
        """echo "server_now_utc < '${utc_cutoff}'\""""))
    assert 7 in sessions(r.db)


def test_mutation_aging_by_ingested_at_lets_a_recompute_restart_the_clock(tmp_path):
    r = run(tmp_path, script_text=_mutate(
        """echo "server_now_utc < '${utc_cutoff}' OR (server_now_utc IS NULL AND ingested_at < '${db_cutoff}')\"""",
        """echo "ingested_at < '${db_cutoff}'\""""))
    assert 5 in sessions(r.db)
    assert 6 not in sessions(r.db)
