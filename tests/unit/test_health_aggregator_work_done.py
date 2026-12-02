"""ktp-data-server-health.sh: ktp-profile-aggregator is watched by the work it does.

The unit is in CRITICAL_SERVICES, which checks is-active only. A daemon parked on a
MySQL metadata lock, or crash-looping under Restart=, passes that. Every cycle moves a
ktp_telemetry_watermarks row, so the age of the newest updated_at is the signal.

Extracted from the shipped script by marker, so renaming or deleting the leg fails here.
"""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-data-server-health.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
NAME = "ktp-aggregator-work-done"

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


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


def rows(mysql_out):
    script = block(NAME) + "\naggregator_work_rows\n"
    env = dict(os.environ, AGGREGATOR_STALE_SEC=shipped_default("AGGREGATOR_STALE_SEC"))
    p = subprocess.run([BASH, "-c", script], input=mysql_out, capture_output=True,
                       text=True, env=env)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", p.stderr
    return [t for t in p.stdout.split("\n") if t.strip()]


STALE = int(shipped_default("AGGREGATOR_STALE_SEC"))


def test_the_default_is_about_three_cycles():
    assert 600 <= STALE <= 1200


def test_a_recent_write_is_quiet():
    assert rows("280\n") == []


def test_the_boundary_is_quiet():
    assert rows("%d\n" % STALE) == []


def test_an_old_write_pages():
    assert rows("%d\n" % (STALE + 1)) == ["ktp-profile-aggregator=stale"]


def test_the_token_carries_no_age():
    assert rows("%d\n" % (STALE + 60)) == rows("%d\n" % (STALE * 50))


def test_an_empty_table_is_its_own_fault():
    assert rows("NULL\n") == ["ktp-profile-aggregator=no-watermarks"]
    assert rows("") == ["ktp-profile-aggregator=no-watermarks"]


def test_the_leg_is_gated_on_the_unit_and_a_failed_query_is_loud():
    text = SCRIPT.read_text(encoding="utf-8")
    after = text.split("# <<< %s" % NAME, 1)[1].split("# ----", 1)[0]
    assert 'if [ -f "$AGGREGATOR_UNIT_FILE" ]' in after
    assert "MAX(updated_at)" in after and "ktp_telemetry_watermarks" in after
    assert 'down+=("ktp-profile-aggregator=query-failed")' in after
