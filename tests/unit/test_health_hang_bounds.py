"""ktp-data-server-health: a hung dependency cannot hold every alert hostage.

The single Discord post is the script's last statement, so one MySQL call or
relay that never answers blocked every alert this check owns and stacked a new
stuck copy each hour. Covers the cron-level lock and timeout, the per-call
MySQL bound, the curl bound, the embed length cap, constant down-set keys, and
the hit-registration scorer that now runs as its own unit.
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
CRON = ROOT / "scripts" / "ktp-data-server-health.cron"
SCORER = ROOT / "scripts" / "ktp-hitreg-score.sh"
SYSTEMD = ROOT / "scripts" / "systemd"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

needs_bash = pytest.mark.skipif(
    shutil.which(BASH) is None or shutil.which("timeout") is None,
    reason="needs bash and coreutils timeout")


def text(p):
    return p.read_text(encoding="utf-8")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    t = text(SCRIPT)
    assert begin in t and end in t, "%s markers are gone from the shipped script" % name
    return t.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def run_bash(tmp_path, body, env=None, name="probe.sh", timeout=60):
    p = tmp_path / name
    p.write_text(body, encoding="utf-8", newline="\n")
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([BASH, p.as_posix()], capture_output=True, text=True,
                          env=e, timeout=timeout)


def fake_mysql(tmp_path, body):
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    m = d / "mysql"
    m.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8", newline="\n")
    m.chmod(0o755)
    return d


# ---- cron line ----------------------------------------------------------

def cron_line():
    lines = [l for l in text(CRON).splitlines() if l.strip() and not l.lstrip().startswith("#")
             and "ktp-data-server-health.sh" in l]
    assert len(lines) == 1, lines
    return lines[0]


def test_cron_line_takes_a_lock_and_an_overall_timeout():
    line = cron_line()
    assert re.search(r"\bflock -n\b", line), line
    assert re.search(r"\btimeout\b[^;]*\b600\b[^;]*/usr/local/bin/ktp-data-server-health\.sh", line), line
    # The lock wraps the timeout, so a killed run releases the lock it held.
    assert line.index("flock") < line.index("timeout") < line.index("ktp-data-server-health.sh")


def test_cron_line_has_no_unescaped_percent():
    # cron turns an unescaped % into a newline and silently cuts the command.
    assert "%" not in cron_line()


# ---- every MySQL call is bounded ----------------------------------------

def test_mysql_wrapper_is_defined_before_the_first_call():
    t = text(SCRIPT)
    define = t.index("mysql() {")
    calls = [m.start() for m in re.finditer(r"(?m)^[^#\n]*\$\(mysql |^[^#\n]*\bif !? ?mysql ", t)]
    assert calls, "no mysql calls found -- the probe is blind"
    assert define < min(calls)


def test_no_call_bypasses_the_wrapper():
    code = [l for l in text(SCRIPT).splitlines() if not l.lstrip().startswith("#")]
    bypass = [l for l in code if re.search(r"(command mysql|/usr/bin/mysql|\\mysql )", l)]
    assert bypass == []


@needs_bash
def test_a_hung_mysql_is_cut_off(tmp_path):
    binp = fake_mysql(tmp_path, "sleep 30")
    body = block("ktp-health-mysql-bound") + \
        'if out=$(mysql hlstatsx -N -B -e "select 1"); then echo GOT; else echo "FAILED rc=$?"; fi\n'
    t0 = time.monotonic()
    r = run_bash(tmp_path, body, env={"PATH": "%s:%s" % (binp, os.environ["PATH"]),
                                       "HEALTH_MYSQL_TIMEOUT": "1"})
    assert time.monotonic() - t0 < 15
    assert "FAILED rc=124" in r.stdout, r.stdout + r.stderr


@needs_bash
def test_a_healthy_mysql_passes_through(tmp_path):
    binp = fake_mysql(tmp_path, 'printf "a\\tb\\n"; echo "$@" >&2')
    body = block("ktp-health-mysql-bound") + 'mysql hlstatsx -N -B -e "select 1"\n'
    r = run_bash(tmp_path, body, env={"PATH": "%s:%s" % (binp, os.environ["PATH"])})
    assert r.returncode == 0
    assert r.stdout == "a\tb\n"
    assert "hlstatsx -N -B -e select 1" in r.stderr


def test_relay_post_is_bounded():
    posts = [l for l in text(SCRIPT).splitlines() if re.search(r"\bcurl\b", l) and not l.lstrip().startswith("#")]
    assert posts, "no curl call found -- the probe is blind"
    for l in posts:
        assert "--max-time" in l, l


# ---- embed length cap ---------------------------------------------------

def cap(tmp_path, desc, maxlen=None):
    env = {"LC_ALL": "C.UTF-8"}
    if maxlen:
        env["HEALTH_DESC_MAX"] = str(maxlen)
    (tmp_path / "desc.txt").write_text(desc, encoding="utf-8", newline="\n")
    body = block("ktp-health-cap") + 'cap_desc "$(cat desc.txt)"\n'
    r = subprocess.run([BASH, "-c", body], capture_output=True, text=True, env={**os.environ, **env},
                       cwd=tmp_path, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


@needs_bash
def test_short_description_is_untouched(tmp_path):
    d = "⚠️ **Services down:**\n• `mysql.service` — state: failed"
    assert cap(tmp_path, d) == d


@needs_bash
def test_long_description_is_capped_with_a_count(tmp_path):
    items = ["• `hltv@%d` — state: inactive" % p for p in range(27020, 27420)]
    d = "⚠️ **Services down:**\n" + "\n".join(items)
    out = cap(tmp_path, d, maxlen=3900)
    assert len(out) <= 3900
    kept = out.count("• ")
    m = re.search(r"\+(\d+) more", out)
    assert m, out[-200:]
    assert kept + int(m.group(1)) == len(items)
    assert kept > 50


@needs_bash
def test_cap_is_applied_before_the_payload_is_built():
    t = text(SCRIPT)
    assert t.index('desc=$(cap_desc "$desc")') < t.index("payload=$(jq -n")


# ---- constant keys ------------------------------------------------------

def test_down_keys_do_not_carry_the_state_they_report():
    code = [l for l in text(SCRIPT).splitlines() if not l.lstrip().startswith("#")]
    offenders = [l for l in code if re.search(r'(down|missing_hltv)\+=\("[^"]*=\$\{?state', l)]
    assert offenders == []


# ---- hit-registration scorer is its own unit ----------------------------

def test_health_script_only_reads_hitreg_quality():
    assert "INSERT INTO ktp_hitreg_quality" not in text(SCRIPT)
    assert "INSERT INTO ktp_hitreg_quality" in text(SCORER)


def test_scorer_timer_is_watched_and_alerts_on_failure():
    m = re.search(r"(?ms)^CRITICAL_TIMERS=\(\n(.*?)^\)", text(SCRIPT))
    assert m and re.search(r"(?m)^\s*ktp-hitreg-score\.timer\s*$", m.group(1))
    assert (SYSTEMD / "ktp-hitreg-score.timer").is_file()
    unit = text(SYSTEMD / "ktp-hitreg-score.service")
    assert "ExecStart=/usr/local/bin/ktp-hitreg-score.sh" in unit
    assert re.search(r"(?m)^TimeoutStartSec=", unit)
    dropin = text(SYSTEMD / "dropins" / "ktp-hitreg-score.service.d" / "00-ktp-onfailure-alert.conf")
    assert re.search(r"(?m)^OnFailure=ktp-systemd-alert@%n\.service$", dropin)


def run_scorer(tmp_path, mysql_body, **env):
    binp = fake_mysql(tmp_path, mysql_body)
    e = {"MYSQL_BIN": str(binp / "mysql")}
    e.update(env)
    return subprocess.run([BASH, SCORER.as_posix()], capture_output=True, text=True,
                          env={**os.environ, **e}, timeout=60)


@needs_bash
def test_scorer_reports_rows_scored(tmp_path):
    r = run_scorer(tmp_path, 'printf "3\\t1\\n"')
    assert r.returncode == 0, r.stderr
    assert "3 half(s) scored" in r.stdout


@needs_bash
def test_scorer_takes_a_server_lock_and_scores_nothing_without_it(tmp_path):
    """A killed client leaves its INSERT running on the server; the next run must not stack."""
    r = run_scorer(tmp_path, 'printf "0\\t0\\n"')
    assert r.returncode == 2
    assert "still holds the lock" in r.stderr
    sql = text(SCORER)
    assert "GET_LOCK('ktp_hitreg_score', 0) INTO @ktp_hitreg_lock" in sql
    assert re.search(r"WHERE @ktp_hitreg_lock = 1\s", sql)


@needs_bash
def test_health_selects_carry_a_server_side_cap(tmp_path):
    binp = fake_mysql(tmp_path, 'echo "$@" >&2')
    body = block("ktp-health-mysql-bound") + 'mysql hlstatsx -N -B -e "select 1"\n'
    r = run_bash(tmp_path, body, env={"PATH": "%s:%s" % (binp, os.environ["PATH"]),
                                       "HEALTH_MYSQL_TIMEOUT": "7"})
    assert "--init-command=SET SESSION max_execution_time=7000" in r.stderr


@needs_bash
def test_scorer_failure_is_exit_2(tmp_path):
    r = run_scorer(tmp_path, 'echo "ERROR 1146: no such table" >&2; exit 1')
    assert r.returncode == 2
    assert "1146" in r.stderr


@needs_bash
def test_scorer_hang_is_exit_2(tmp_path):
    t0 = time.monotonic()
    r = run_scorer(tmp_path, "sleep 30", HITREG_SCORE_TIMEOUT="1")
    assert r.returncode == 2
    assert time.monotonic() - t0 < 15


@needs_bash
def test_scorer_rejects_a_non_numeric_limit(tmp_path):
    r = run_scorer(tmp_path, 'printf "0\\t1\\n"', HITREG_SCORE_LIMIT="5; DROP TABLE x")
    assert r.returncode == 2


# ---- one deadline across every bounded call -------------------------------

@needs_bash
def test_calls_share_one_deadline(tmp_path):
    """Per-call bounds alone summed past cron's 600s, so the run was killed before posting."""
    binp = fake_mysql(tmp_path, "sleep 30")
    body = block("ktp-health-mysql-bound") + (
        'for i in 1 2 3 4 5; do mysql -e x; echo "rc=$?"; done\n'
        'bounded 60 sleep 30; echo "rc=$?"\n')
    t0 = time.monotonic()
    r = run_bash(tmp_path, body, env={"PATH": "%s:%s" % (binp, os.environ["PATH"]),
                                       "HEALTH_MYSQL_TIMEOUT": "60", "HEALTH_BUDGET_SEC": "3"})
    assert time.monotonic() - t0 < 15, r.stdout
    assert r.stdout.split().count("rc=124") == 6, r.stdout


@needs_bash
def test_control_a_fast_call_inside_the_budget_passes(tmp_path):
    body = block("ktp-health-mysql-bound") + 'bounded 60 true; echo "rc=$?"\n'
    r = run_bash(tmp_path, body, env={"HEALTH_BUDGET_SEC": "30"})
    assert "rc=0" in r.stdout


def test_the_budget_leaves_room_for_the_post_inside_the_cron_bound():
    budget = int(re.search(r'HEALTH_BUDGET_SEC:-(\d+)', text(SCRIPT)).group(1))
    outer = int(re.search(r"timeout --kill-after=\d+ (\d+) ", cron_line()).group(1))
    post = int(re.search(r"curl -sS --connect-timeout \d+ --max-time (\d+)", text(SCRIPT)).group(1))
    assert budget + 60 + post < outer


def test_no_bare_timeout_bypasses_the_deadline():
    code = [l for l in text(SCRIPT).splitlines() if not l.lstrip().startswith("#")]
    assert [l for l in code if re.search(r"\$\(timeout \d+ ", l)] == []
