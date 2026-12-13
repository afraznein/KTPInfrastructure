"""scripts/ktp-mysql-slow-log.logrotate: the shape that keeps the slow log rotating safely.

⛔ What this does NOT prove: that logrotate or mysqld accept it. The rotation and the
postrotate call were exercised with logrotate 3.21 on a temp copy (paths and user swapped);
the live path is the data server's `slow_query_log_file`, read there.
"""
import pathlib
import re

ROTATE = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-mysql-slow-log.logrotate"
RAW = ROTATE.read_bytes()
TEXT = RAW.decode("utf-8")
BODY = "\n".join(l for l in TEXT.splitlines() if not l.lstrip().startswith("#"))


def test_lf_only():
    """A CR inside a postrotate line reaches /bin/sh as part of the command."""
    assert b"\r" not in RAW


def test_rotates_the_datadir_slow_log():
    assert re.search(r"(?m)^/var/lib/mysql/neindataatl-slow\.log$", BODY)


def test_flushes_only_the_slow_log():
    """A bare flush-logs would also rotate the binary logs."""
    assert "FLUSH SLOW LOGS" in BODY
    assert "flush-logs" not in BODY


def test_keeps_eight_compressed_weeks_with_a_plain_dot_one():
    for line in ("weekly", "rotate 8", "compress", "delaycompress", "su mysql mysql",
                 "create 0640 mysql mysql", "missingok", "notifempty"):
        assert re.search(r"(?m)^\s+%s$" % re.escape(line), BODY), line


def test_no_copytruncate():
    """copytruncate drops lines written during the copy; mysqld reopens on flush instead."""
    assert "copytruncate" not in BODY
