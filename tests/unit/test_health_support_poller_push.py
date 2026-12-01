"""ktp-data-server-health.sh: the support-poller /servers push is watched by its stamp.

The poller writes the stamp only after a push the site accepted, so its age catches a
lost secret, a refused push and a timer that stopped. Gated on the poller's state dir.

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
NAME = "support-poller-push"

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


def run(tmp_path, installed=True, stamp_age=None):
    state = tmp_path / "support-web"
    if installed:
        state.mkdir(exist_ok=True)
    stamp = tmp_path / "last-push"
    if stamp_age is not None:
        stamp.write_text("1\n")
        when = time.time() - stamp_age
        os.utime(stamp, (when, when))
    script = "down=()\n" + block(NAME) + '\nprintf "%s\n" "${down[@]}"\n'
    env = dict(os.environ,
               SUPPORT_PUSH_DIR=str(state).replace("\\", "/"),
               SUPPORT_PUSH_STAMP=str(stamp).replace("\\", "/"),
               SUPPORT_PUSH_STALE_SEC=shipped_default("SUPPORT_PUSH_STALE_SEC"))
    p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", "the leg wrote to stderr, so a quiet result proves nothing: %s" % p.stderr
    return [t for t in p.stdout.split("\n") if t.strip()]


def test_a_fresh_stamp_is_quiet(tmp_path):
    assert run(tmp_path, stamp_age=60) == []


def test_a_stale_stamp_pages(tmp_path):
    stale = int(shipped_default("SUPPORT_PUSH_STALE_SEC"))
    assert run(tmp_path, stamp_age=stale + 60) == ["support-poller-push=stale"]


def test_an_installed_poller_with_no_stamp_is_absent(tmp_path):
    assert run(tmp_path) == ["support-poller-push-stamp=absent"]


def test_nothing_pages_where_the_poller_is_not_installed(tmp_path):
    assert run(tmp_path, installed=False) == []
    assert run(tmp_path, installed=False, stamp_age=10 ** 6) == []


def test_the_token_carries_no_age(tmp_path):
    stale = int(shipped_default("SUPPORT_PUSH_STALE_SEC"))
    assert run(tmp_path, stamp_age=stale + 60) == run(tmp_path, stamp_age=stale + 7200)


def test_the_window_tolerates_a_few_missed_minutes_and_less_than_the_sweep():
    """The timer runs every 60s and the sweep hourly, so a stale stamp is found within the hour."""
    stale = int(shipped_default("SUPPORT_PUSH_STALE_SEC"))
    assert 300 <= stale < 3600


def test_the_poller_writes_the_stamp_the_leg_reads():
    poller = SCRIPT.parents[1] / "services" / "support-poller" / "tools" / "run_poller.py"
    assert 'PUSH_STAMP_DEFAULT = "%s"' % shipped_default("SUPPORT_PUSH_STAMP") in poller.read_text(encoding="utf-8")
