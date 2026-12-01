"""ktp-match-retention.py must not exit 0 when the ledger lock was held elsewhere.

Without the lock the candidate set is empty by construction, so the run printed
zero candidates and exited 0 -- indistinguishable from a night with nothing to
purge. The SQL now reports whether it got the lock and the script exits on it.
"""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "ktp-match-retention.py"
SPEC = importlib.util.spec_from_file_location("ktp_match_retention_lock", SCRIPT)
retention = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retention)


@pytest.mark.parametrize("apply", [False, True])
def test_the_lock_outcome_is_reported_before_any_work(apply):
    sql = retention.build_sql(14, apply=apply)
    assert sql.index("retention_lock=held") < sql.index("START TRANSACTION")
    assert sql.index("GET_LOCK") < sql.index("retention_lock=held")


def test_exit_status():
    got = "retention_lock\nretention_lock=acquired\ncandidate_matches\n0\n"
    held = "retention_lock\nretention_lock=held\ncandidate_matches\n0\n"
    assert retention.exit_status(0, got) == 0
    assert retention.exit_status(0, held) == retention.EXIT_LOCK_HELD
    assert retention.exit_status(1, got) == retention.EXIT_MYSQL_FAILED
    assert retention.EXIT_LOCK_HELD not in (0, 1)


def _fake_mysql(tmp_path, answer):
    fake = tmp_path / "fake_mysql.py"
    fake.write_text(
        "import sys\nsys.stdin.read()\n"
        f"print('retention_lock')\nprint({answer!r})\nprint('candidate_matches')\nprint(0)\n",
        encoding="utf-8")
    if os.name == "nt":
        launcher = tmp_path / "mysql.cmd"
        launcher.write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
    else:
        launcher = tmp_path / "mysql"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n',
                            encoding="utf-8")
        launcher.chmod(0o755)
    return launcher


@pytest.mark.parametrize("answer,code", [("retention_lock=acquired", 0),
                                         ("retention_lock=held", 3)])
def test_main_end_to_end(tmp_path, monkeypatch, capsys, answer, code):
    monkeypatch.setattr(sys, "argv", ["ktp-match-retention", "--mysql-bin",
                                      str(_fake_mysql(tmp_path, answer))])
    assert retention.main() == code
    assert answer in capsys.readouterr().out
