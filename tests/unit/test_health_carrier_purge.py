"""ktp-data-server-health.sh: the weekly carrier purge is watched by its completion stamp.

The purge touches the stamp only after a complete real run, so its age catches a killed
sweep, a failed delete and a cron line that stopped firing. Gated on an enabled cron job,
with one window of grace after the job is enabled.

Extracted from the shipped script by marker, so renaming or deleting the leg fails here.
"""
import os
import pathlib
import re
import shutil
import subprocess
import time

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-data-server-health.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
NAME = "ktp-carrier-purge-work-done"
DAY = 86400

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None or os.name == "nt",
                                reason="needs bash and GNU stat")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    text = SCRIPT.read_text(encoding="utf-8")
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def shipped_default(var):
    text = SCRIPT.read_text(encoding="utf-8")
    m = re.search(r'^%s="\$\{%s:-([^}]+)\}"' % (var, var), text, re.M)
    assert m, "%s default is gone from the shipped script" % var
    return m.group(1)


def _age(path, seconds):
    when = time.time() - seconds
    os.utime(path, (when, when))


def run(tmp_path, cron_line="20 5 * * 0 root DRY_RUN=0 /usr/local/bin/ktp-credential-carrier-purge.sh",
        cron_age=30 * DAY, stamp_age=None):
    cron = tmp_path / "ktp-credential-carrier-purge"
    if cron_line is not None:
        cron.write_text("# header\n%s\n" % cron_line, encoding="utf-8", newline="\n")
        _age(cron, cron_age)
    stamp = tmp_path / "last-complete"
    if stamp_age is not None:
        stamp.write_text("")
        _age(stamp, stamp_age)
    script = "down=()\n" + block(NAME) + '\nprintf "%s\\n" "${down[@]}"\n'
    env = dict(os.environ, CARRIER_PURGE_CRON=str(cron), CARRIER_PURGE_STAMP=str(stamp),
               CARRIER_PURGE_STALE_SEC=shipped_default("CARRIER_PURGE_STALE_SEC"))
    p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", p.stderr
    return [t for t in p.stdout.split("\n") if t.strip()]


def test_a_stamp_from_last_sunday_is_quiet(tmp_path):
    assert run(tmp_path, stamp_age=6 * DAY) == []


def test_a_stamp_older_than_a_week_and_a_day_pages(tmp_path):
    assert run(tmp_path, stamp_age=9 * DAY) == ["ktp-carrier-purge=stale"]


def test_no_stamp_on_a_job_enabled_long_ago_pages(tmp_path):
    assert run(tmp_path) == ["ktp-carrier-purge-stamp=absent"]


def test_no_stamp_on_a_job_enabled_this_week_is_quiet(tmp_path):
    assert run(tmp_path, cron_age=2 * DAY) == []


def test_a_commented_out_job_is_not_watched(tmp_path):
    assert run(tmp_path, cron_line="# 20 5 * * 0 root /usr/local/bin/ktp-credential-carrier-purge.sh") == []


def test_no_cron_file_is_not_watched(tmp_path):
    assert run(tmp_path, cron_line=None) == []
