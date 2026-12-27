"""ktp-data-server-health.sh reports a unit-failure alert that could not be posted.

`ktp-systemd-alert.py` appends a line to its failed-send log and exits nonzero, but it
runs as the OnFailure= unit, so nothing reads that exit. This sweep reads the log. The
leg is extracted from the shipped script by marker, so it cannot drift from this test.
"""
import os
import pathlib
import re
import shutil
import subprocess
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ktp-data-server-health.sh"
WRITER = REPO / "scripts" / "ktp-systemd-alert.py"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
ITEM = "systemd-alert-page=undelivered"

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


def shipped():
    return SCRIPT.read_text(encoding="utf-8")


def leg():
    begin, end = "# >>> ktp-systemd-alert-page", "# <<< ktp-systemd-alert-page"
    text = shipped()
    assert begin in text and end in text, "the health check does not read the failed-send log"
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def window():
    m = re.search(r'^SYSTEMD_ALERT_FAILED_SEC="\$\{SYSTEMD_ALERT_FAILED_SEC:-(\d+)\}"', shipped(), re.M)
    assert m, "the window's default is gone"
    return int(m.group(1))


def verdict(tmp_path, body=None, age=0):
    log = tmp_path / "failed.log"
    if body is not None:
        log.write_text(body, encoding="utf-8", newline="\n")
        then = time.time() - age
        os.utime(log, (then, then))
    probe = tmp_path / "probe.sh"
    probe.write_text(
        "set -Eeuo pipefail\ndown=()\n"
        'SYSTEMD_ALERT_FAILED_LOG="%s"\nSYSTEMD_ALERT_FAILED_SEC=%d\n%s\n'
        'printf "%%s\\n" "${down[@]:-}"\n' % (log.as_posix(), window(), leg()),
        encoding="utf-8", newline="\n")
    r = subprocess.run([BASH, probe.as_posix()], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


LINE = "2026-01-01T00:00:00Z some.service relay http 500\n"


def test_a_lost_alert_is_reported(tmp_path):
    assert verdict(tmp_path, LINE, age=3600) == ITEM


def test_it_clears_once_the_window_passes(tmp_path):
    assert verdict(tmp_path, LINE, age=window() + 600) == ""


def test_the_window_outlives_the_hourly_cadence():
    assert window() >= 2 * 3600


def test_no_log_is_quiet(tmp_path):
    assert verdict(tmp_path) == ""


def test_a_log_logrotate_just_recreated_is_quiet(tmp_path):
    assert verdict(tmp_path, "", age=0) == ""


def test_the_writer_and_the_reader_name_the_same_file():
    m = re.search(r'SYSTEMD_ALERT_FAILED_LOG:-([^}"]+)\}', shipped())
    assert m and m.group(1) in WRITER.read_text(encoding="utf-8")
