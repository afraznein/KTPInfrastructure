"""ktp-data-server-health.sh: lan-web is asked over HTTP, not through is-active.

A hung worker and a lost database both leave the unit `active`, so the leg pages
unless /health answers 200 with the database up. Gated on the unit file.

Extracted from the shipped script by marker, so renaming or deleting the leg fails here.
"""
import os
import pathlib
import re
import shutil
import subprocess
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ktp-data-server-health.sh"
UNIT = ROOT / "sites" / "lan-web" / "deploy" / "lan-web.service"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
KEY = "lan-web-health=failing"

pytestmark = pytest.mark.skipif(
    shutil.which(BASH) is None or shutil.which("timeout") is None,
    reason="needs bash and coreutils timeout")


def text():
    return SCRIPT.read_text(encoding="utf-8")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    t = text()
    assert begin in t and end in t, "%s markers are gone from the shipped script" % name
    return t.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def shipped_default(var):
    m = re.search(r'^%s="\$\{%s:-([^}]+)\}"' % (var, var), text(), re.M)
    assert m, "%s default is gone from the shipped script" % var
    return m.group(1)


def fake_curl(tmp_path, body):
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    c = d / "curl"
    c.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8", newline="\n")
    c.chmod(0o755)
    return d


def run(tmp_path, curl=None, installed=True, url=None, budget=60):
    unit = tmp_path / "lan-web.service"
    if installed:
        unit.write_text("[Service]\n", encoding="utf-8")
    script = ("declare -A detail=()\ndown=()\n" + block("ktp-health-mysql-bound") + block("lan-web-health")
              + 'for k in "${down[@]}"; do printf "%s\\t%s\\n" "$k" "${detail[$k]}"; done\n')
    p = tmp_path / "probe.sh"
    p.write_text(script, encoding="utf-8", newline="\n")
    env = dict(os.environ,
               LAN_WEB_UNIT_FILE=unit.as_posix(),
               LAN_WEB_HEALTH_URL=url or shipped_default("LAN_WEB_HEALTH_URL"),
               HEALTH_DEADLINE=str(int(time.time()) + budget))
    if curl is not None:
        env["PATH"] = fake_curl(tmp_path, curl).as_posix() + os.pathsep + env["PATH"]
    r = subprocess.run([BASH, p.as_posix()], capture_output=True, text=True, env=env, timeout=90)
    assert r.returncode == 0, r.stderr
    assert r.stderr == "", "the leg wrote to stderr, so a quiet result proves nothing: %s" % r.stderr
    return [tuple(l.split("\t", 1)) for l in r.stdout.split("\n") if l.strip()]


def answer(body, code):
    return "printf '%%s\\n%%s' '%s' '%s'" % (body, code)


def test_a_healthy_service_is_quiet(tmp_path):
    assert run(tmp_path, answer('{"status":"ok","db":"ok","migration":"0042_rules_text.sql"}', 200)) == []


def test_a_lost_database_pages(tmp_path):
    rows = run(tmp_path, answer('{"status":"degraded","db":"unreachable"}', 503))
    assert [k for k, _ in rows] == [KEY]
    assert "HTTP 503" in rows[0][1] and "unreachable" in rows[0][1]


def test_a_200_without_the_database_line_pages(tmp_path):
    assert [k for k, _ in run(tmp_path, answer("<html>maintenance</html>", 200))] == [KEY]


def test_a_service_that_is_not_listening_pages(tmp_path):
    rows = run(tmp_path, url="http://127.0.0.1:9/health")
    assert [k for k, _ in rows] == [KEY]


def test_a_hung_service_is_cut_off_and_pages(tmp_path):
    started = time.time()
    rows = run(tmp_path, "sleep 60", budget=3)
    assert [k for k, _ in rows] == [KEY]
    assert time.time() - started < 30


def test_nothing_pages_where_lan_web_is_not_installed(tmp_path):
    assert run(tmp_path, "exit 7", installed=False) == []


def test_the_key_carries_no_status(tmp_path):
    a = run(tmp_path, answer("{}", 503))
    b = run(tmp_path, answer("{}", 502))
    assert [k for k, _ in a] == [k for k, _ in b] == [KEY]


def test_the_default_url_is_the_port_the_unit_listens_on():
    port = re.search(r"--port (\d+)", UNIT.read_text(encoding="utf-8")).group(1)
    assert shipped_default("LAN_WEB_HEALTH_URL") == "http://127.0.0.1:%s/health" % port
