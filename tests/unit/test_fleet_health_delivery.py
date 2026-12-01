"""ktp-fleet-health.sh: an alert that did not land is not recorded as sent.

`curl ... || true` followed by a state flip meant a refused webhook post moved
ALERT_STATE to unhealthy anyway, and because alerts fire on transitions only,
that outage was never announced. The whole script runs here against stubs.
"""
import os
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "monitoring" / "fleet-health" / "ktp-fleet-health.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

STUBS = {
    "pgrep": '#!/usr/bin/env bash\nif [ "$1" = "-c" ]; then echo "$FAKE_RUNNING"; exit 0; fi\nexit 1\n',
    "crontab": '#!/usr/bin/env bash\nfor i in 1 2 3 4 5; do echo "* * * * * ./dodserver monitor"; done\n',
    "df": '#!/usr/bin/env bash\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
          'echo "/dev/x 100 10 90 10% /"\n',
    "curl": '#!/usr/bin/env bash\necho "$*" >> "$HOME/curl.log"\nexit "${FAKE_CURL_RC:-0}"\n',
    "hostname": '#!/usr/bin/env bash\necho testhost\n',
}


@pytest.fixture
def home(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in STUBS.items():
        f = bindir / name
        f.write_text(body, encoding="utf-8", newline="\n")
        f.chmod(0o755)
    cfg = tmp_path / ".ktp-fleet-health"
    cfg.mkdir()
    (cfg / "config.sh").write_text(
        'WEBHOOK_URL="http://hook.invalid"\nTHRESHOLD_MINUTES=1\nDISK_MOUNTS="/"\n',
        encoding="utf-8", newline="\n")
    env = dict(os.environ)
    env.update(HOME=str(tmp_path), PATH="%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]))
    return tmp_path, env


def run(home, **extra):
    tmp, env = home
    e = dict(env)
    e.update(extra)
    r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=e, timeout=60)
    state = (tmp / ".ktp-fleet-health" / "state").read_text(encoding="utf-8")
    return r, state


def test_a_refused_degraded_post_keeps_the_state_healthy(home):
    r, state = run(home, FAKE_RUNNING="3", FAKE_CURL_RC="22")
    assert "ALERT_STATE=healthy" in state, state
    assert "alert NOT delivered" in r.stderr

    r, state = run(home, FAKE_RUNNING="3")
    assert "ALERT_STATE=unhealthy" in state, "the retry did not post and latch"


def test_a_refused_recovery_post_keeps_the_state_unhealthy(home):
    run(home, FAKE_RUNNING="3")
    r, state = run(home, FAKE_RUNNING="5", FAKE_CURL_RC="22")
    assert "ALERT_STATE=unhealthy" in state
    r, state = run(home, FAKE_RUNNING="5")
    assert "ALERT_STATE=healthy" in state


def test_the_post_fails_on_http_errors():
    src = SCRIPT.read_text(encoding="utf-8")
    line = [l for l in src.splitlines() if "curl " in l and "WEBHOOK_URL" in l][0]
    assert "--fail" in line and "-m 10" in line
