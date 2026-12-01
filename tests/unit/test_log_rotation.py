"""scripts/ktp-log-rotation.sh rotates plugin and LinuxGSM logs, never HLDS game logs.

The HLDS logs in serverfiles/dod/logs feed the stats pipeline and have their own
pruning. The old script also tee'd into the file its cron line appended to, so
every line landed twice.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "ktp-log-rotation.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or os.name == "nt", reason="needs bash and GNU find")


def _aged(path: Path, days: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("line\n")
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
    return path


def _run(home: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, HOME=str(home))
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True,
                          text=True, timeout=60)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    inst = tmp_path / "dod-27015"
    amxx = inst / "serverfiles" / "dod" / "addons" / "ktpamx" / "logs"
    _aged(amxx / "L20260101.log", 90)
    _aged(amxx / "L20260930.log", 40)
    _aged(amxx / "L20261128.log", 2)
    _aged(inst / "log" / "console" / "old-console.log", 90)
    _aged(inst / "log" / "script" / "mid-script.log", 40)
    _aged(inst / "serverfiles" / "dod" / "logs" / "L0101000.log", 400)
    (inst / "log" / "server").symlink_to(inst / "serverfiles" / "dod" / "logs")
    return tmp_path


def test_plugin_and_linuxgsm_logs_rotate_hlds_logs_do_not(home: Path):
    r = _run(home)
    assert r.returncode == 0, r.stderr
    inst = home / "dod-27015"
    amxx = inst / "serverfiles" / "dod" / "addons" / "ktpamx" / "logs"
    assert not (amxx / "L20260101.log").exists()
    assert not (amxx / "L20260101.log.gz").exists()
    assert (amxx / "L20260930.log.gz").exists()
    assert (amxx / "L20261128.log").exists()
    assert not (inst / "log" / "console" / "old-console.log").exists()
    assert (inst / "log" / "script" / "mid-script.log.gz").exists()
    assert (inst / "serverfiles" / "dod" / "logs" / "L0101000.log").exists()


def test_each_log_line_is_written_once(home: Path):
    log = home / "log" / "log-rotation.log"
    log.parent.mkdir()
    with open(log.parent / "cron-stdout", "w") as out:
        subprocess.run(["bash", str(SCRIPT)], env=dict(os.environ, HOME=str(home)),
                       stdout=out, stderr=subprocess.PIPE, timeout=60, check=True)
    lines = log.read_text().splitlines()
    assert sum("Log Rotation Started" in ln for ln in lines) == 1
    assert (log.parent / "cron-stdout").read_text() == ""


def test_dry_run_changes_nothing(home: Path):
    before = sorted(p for p in home.rglob("*") if p.is_file() and "log-rotation" not in p.name)
    r = _run(home, "--dry-run")
    assert r.returncode == 0, r.stderr
    after = sorted(p for p in home.rglob("*") if p.is_file() and "log-rotation" not in p.name)
    assert before == after


def test_no_instance_directory_is_could_not_look(tmp_path: Path):
    assert _run(tmp_path).returncode == 2
