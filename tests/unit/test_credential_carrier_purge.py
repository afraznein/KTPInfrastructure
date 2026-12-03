"""scripts/ktp-credential-carrier-purge.sh must spare live scripts and rollback pins.

A bare `*-backup-*` pattern matched `ktp-backup-watchdog.sh` and its cron file, and
the sweep reached the `/root/*-backups` folders that hold the only copy of what was
live before a deploy. Both are exercised against a tmp tree in dry-run mode.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "ktp-credential-carrier-purge.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or os.name == "nt",
    reason="needs bash and GNU find",
)


def _old(path: Path, days: int = 200) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n")
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
    return path


def _run(tmp: Path, scan: list[Path], ctime: str = "off") -> subprocess.CompletedProcess:
    protected = tmp / "protected"
    protected.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        DRY_RUN="1",
        PROTECTED_DIR=str(protected),
        SCAN_DIRS=" ".join(str(s) for s in scan),
        ROLLBACK_PIN_PARENT=str(tmp / "root"),
    )
    if ctime is not None:
        env["CTIME_DAYS"] = ctime   # utime cannot age ctime, so most tests switch that clock off
    else:
        env.pop("CTIME_DAYS", None)
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True,
                          env=env, timeout=60)


def _would_delete(out: str) -> set[str]:
    return {line.split("would delete ", 1)[1].split(" (", 1)[0]
            for line in out.splitlines() if "would delete " in line}


def test_watchdog_script_and_cron_file_are_not_carriers(tmp_path: Path):
    bin_dir = tmp_path / "bin"
    cron = tmp_path / "cron.d"
    watchdog = _old(bin_dir / "ktp-backup-watchdog.sh")
    cronfile = _old(cron / "ktp-backup-watchdog")
    dated = _old(bin_dir / "chi-configs-backup-20260713.tgz")
    bak = _old(bin_dir / "foo.sh.bak-20260101")
    r = _run(tmp_path, [bin_dir, cron])
    assert r.returncode == 0, r.stderr
    assert "PURGE_COMPLETE" in r.stdout
    hits = _would_delete(r.stdout)
    assert str(watchdog) not in hits
    assert str(cronfile) not in hits
    # positive controls: the same run still finds real backup-shaped names
    assert str(dated) in hits
    assert str(bak) in hits


def test_rollback_pin_folders_are_spared(tmp_path: Path):
    root = tmp_path / "root"
    pins = [
        _old(root / "netcode-backups" / "dodserver.cfg.bak-20260101"),
        _old(root / "deploy-backups" / "x.amxx.bak-20260101"),
        _old(root / "install-backups" / "y.bak"),
        _old(root / "future-backups" / "z.orig"),
    ]
    loose = _old(root / "stray.cfg.bak")
    r = _run(tmp_path, [root])
    assert r.returncode == 0, r.stderr
    hits = _would_delete(r.stdout)
    for p in pins:
        assert str(p) not in hits
    assert str(loose) in hits


def test_fresh_copy_of_an_old_file_is_spared(tmp_path: Path):
    # cp -a / cp -p keep the original's mtime; the copy's ctime is now. Default settings only.
    runner = tmp_path / "opt" / "ktp-tier2-runner" / "serverfiles"
    fresh = _old(runner / "KTPPracticeMode.amxx.bak-20261203-072842")
    r = _run(tmp_path, [tmp_path / "opt"], ctime=None)
    assert r.returncode == 0, r.stderr
    assert "PURGE_COMPLETE" in r.stdout
    assert str(fresh) not in _would_delete(r.stdout)
    # control: with the copy clock off, the same file is a carrier, so the test can fail
    r2 = _run(tmp_path, [tmp_path / "opt"], ctime="off")
    assert str(fresh) in _would_delete(r2.stdout)


def test_cron_never_disables_the_copy_clock():
    cron = (Path(__file__).parents[2] / "scripts" / "cron.d" / "ktp-credential-carrier-purge").read_text()
    job = [l for l in cron.splitlines() if l.strip() and not l.lstrip().startswith("#") and "purge.sh" in l]
    assert job, "job line not found"
    assert all("CTIME_DAYS" not in l for l in job)
