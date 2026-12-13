"""ktp-ac-retention.sh: the success stamp, and the weapon horizon a bare run uses.

The health leg keyed on the log's mtime, which a run that aborts on a MySQL error
still moves. The stamp is touched only after every sweep has finished, so it is the
signal a health check can trust. Runs the shipped script whole under the sibling
module's fake mysql.
"""
import re

from tests.unit.test_ac_retention_net_identity import SCRIPT, run_script


def _stamp(tmp_path):
    return tmp_path / "state" / "last-success"


def test_a_completed_run_touches_the_stamp(tmp_path):
    r = run_script(tmp_path)
    assert r.rc == 0, r.err
    assert "ac-retention: done" in r.out
    assert _stamp(tmp_path).is_file()


def test_a_run_that_aborts_mid_sweep_leaves_no_stamp(tmp_path):
    # Non-vacuity: the same harness with the table renamed out from under sweep 3
    # makes mysql fail, and set -e stops the script before the stamp. Sweep 3, not 2:
    # the weapon sweeps are skipped on an empty table, so a broken DELETE there never runs.
    text = SCRIPT.read_text(encoding="utf-8")
    assert "DELETE FROM ktp_ac_session_tokens " in text
    broken = text.replace(
        "DELETE FROM ktp_ac_session_tokens ", "DELETE FROM ktp_ac_no_such_table ")
    r = run_script(tmp_path, script_text=broken)
    assert r.rc != 0
    assert "ac-retention: done" not in r.out
    assert not _stamp(tmp_path).exists()


def test_a_dry_run_does_not_touch_the_stamp(tmp_path):
    r = run_script(tmp_path, env={"DRY_RUN": "1"})
    assert r.rc == 0, r.err
    assert not _stamp(tmp_path).exists()


def test_the_weapon_default_is_the_ruled_hold():
    m = re.search(r'^WEAPON_RETENTION_DAYS="\$\{WEAPON_RETENTION_DAYS:-(\d+)\}"',
                  SCRIPT.read_text(encoding="utf-8"), re.M)
    assert m, "weapon default is gone from the shipped script"
    assert int(m.group(1)) == 36500


def test_a_bare_run_sends_the_ruled_horizon_to_mysql(tmp_path):
    r = run_script(tmp_path)
    assert r.rc == 0, r.err
    assert "ktp_ac_weapon_hits" in r.sql
    assert "INTERVAL 36500 DAY" in r.sql
    assert "INTERVAL 365 DAY" not in r.sql
