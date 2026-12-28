"""ktp-data-server-health.sh: a daily report that was not written alerts, judged by its date.

The leg is extracted from the shipped script by marker, so renaming or deleting it fails here.
"""
import os
import pathlib
import re
import shutil
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-data-server-health.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
UNIT = "ktp-example-report"
MISSING = "daily-report:%s=missing" % UNIT

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


def shipped(name):
    text = SCRIPT.read_text(encoding="utf-8")
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    due = re.search(r'^DAILY_REPORT_DUE_SEC="\$\{DAILY_REPORT_DUE_SEC:-(\d+)\}"', text, re.M)
    assert due, "the shipped default is gone"
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0], due.group(1)


def rows(tmp_path, now, days=(), units=(UNIT,), content="x", mtime=None):
    """`now` is Eastern wall-clock time; returns {key: detail}."""
    etc, lib = tmp_path / "etc", tmp_path / "lib"
    etc.mkdir()
    for unit in units:
        (etc / (unit + ".timer")).write_text("[Timer]\n")
        (lib / unit).mkdir(parents=True)
    for day in days:
        f = lib / UNIT / ("report-%s.txt" % day)
        f.write_text(content)
        if mtime:
            os.utime(f, (mtime, mtime))
    body, due = shipped("ktp-daily-reports")
    epoch = int(datetime.fromisoformat(now).replace(tzinfo=ZoneInfo("America/New_York")).timestamp())
    script = 'set -Eeuo pipefail\nDAILY_REPORT_DUE_SEC=%s\nDAILY_REPORT_UNIT_DIR="%s"\n' \
             'DAILY_REPORT_STATE_ROOT="%s"\n%s\ndaily_report_rows %d\n' % (due, etc.as_posix(), lib.as_posix(), body, epoch)
    probe = tmp_path / "probe.sh"
    probe.write_text(script, encoding="utf-8", newline="\n")
    p = subprocess.run([BASH, probe.as_posix()], capture_output=True, text=True)
    assert p.returncode == 0 and p.stderr == "", p.stderr
    return dict(line.split("\t") for line in p.stdout.splitlines())


def test_yesterdays_report_is_quiet(tmp_path):
    assert rows(tmp_path, "2026-01-11T09:00", ["2026-01-09", "2026-01-10"]) == {}


@pytest.mark.parametrize("now, missing", [("2026-01-11T07:30", False), ("2026-01-11T08:30", True)])
def test_a_missed_morning_alerts_once_the_report_is_overdue(tmp_path, now, missing):
    assert (MISSING in rows(tmp_path, now, ["2026-01-08", "2026-01-09"])) is missing


def test_a_rerun_for_an_old_day_does_not_hide_the_gap(tmp_path):
    """Its mtime is newer than any other report's; only the day it covers counts."""
    now = datetime(2026, 1, 11, 9, 0, tzinfo=ZoneInfo("America/New_York")).timestamp()
    found = rows(tmp_path, "2026-01-11T09:00", ["2026-01-05"], mtime=now - 60)
    assert "no report for 2026-01-10" in found[MISSING]
    assert "newest is for 2026-01-05" in found[MISSING]


def test_no_report_at_all_and_an_empty_one_are_missing(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert MISSING in rows(tmp_path / "a", "2026-01-11T09:00")
    assert MISSING in rows(tmp_path / "b", "2026-01-11T09:00", ["2026-01-10"], content="")


def test_a_report_dated_in_the_future_does_not_count(tmp_path):
    assert MISSING in rows(tmp_path, "2026-01-11T09:00", ["2099-01-01"])


def test_only_installed_daily_report_timers_are_watched(tmp_path):
    assert rows(tmp_path, "2026-01-11T09:00", units=("ktp-reports", "ktp-weekly-outliers")) == {}


def test_each_unit_is_judged_on_its_own_reports(tmp_path):
    found = rows(tmp_path, "2026-01-11T09:00", ["2026-01-10"], units=(UNIT, "ktp-other-report"))
    assert list(found) == ["daily-report:ktp-other-report=missing"]


def test_the_shipped_script_adds_the_rows_to_the_down_set():
    text = SCRIPT.read_text(encoding="utf-8")
    call = text.index('<<< "$(daily_report_rows "$(date +%s)")"')
    assert 'down+=("$report_key")' in text[text.index("# <<< ktp-daily-reports"):call]
