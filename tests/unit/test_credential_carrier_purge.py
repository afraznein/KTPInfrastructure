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


def _run(tmp: Path, scan: list[Path], ctime: str = "off", dry_run: str = "1",
         path_prefix: Path | None = None) -> subprocess.CompletedProcess:
    protected = tmp / "protected"
    protected.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        DRY_RUN=dry_run,
        PROTECTED_DIR=str(protected),
        SCAN_DIRS=" ".join(str(s) for s in scan),
        ROLLBACK_PIN_PARENT=str(tmp / "root"),
        PURGE_STAMP=str(tmp / "stamp" / "last-success"),
    )
    if path_prefix is not None:
        env["PATH"] = "%s:%s" % (path_prefix, os.environ["PATH"])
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



# -- the armed delete branch ---------------------------------------------------

def test_a_real_run_deletes_old_carriers_and_spares_the_rest(tmp_path: Path):
    scan = tmp_path / "opt"
    carrier = _old(scan / "app" / "settings.json.bak-20260101")
    young = _old(scan / "app" / "settings.json.bak-20261201", days=5)
    live = _old(scan / "app" / "settings.json")
    pin = _old(tmp_path / "root" / "deploy-backups" / "x.amxx.bak-20260101")
    r = _run(tmp_path, [scan, tmp_path / "root"], dry_run="0")
    assert r.returncode == 0, r.stderr
    assert not carrier.exists()
    assert young.exists() and live.exists() and pin.exists()
    assert "deleted %s" % carrier in r.stdout
    assert (tmp_path / "stamp" / "last-success").exists()


def test_a_find_that_fails_is_not_a_complete_sweep(tmp_path: Path):
    """The listing came from a process substitution, so a find that died printed
    SWEEP_COMPLETE over a partial listing and the run still reported success."""
    scan = tmp_path / "opt"
    _old(scan / "x.bak")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "find"
    stub.write_text("#!/bin/sh\nexit 1\n", newline="\n")
    stub.chmod(0o755)
    r = _run(tmp_path, [scan], path_prefix=bindir)
    assert r.returncode == 1
    assert "SWEEP_COMPLETE" not in r.stdout and "SWEEP_INCOMPLETE" in r.stdout
    assert "PURGE_COMPLETE" not in r.stdout
    assert not (tmp_path / "stamp" / "last-success").exists()


# -- the health check that watches it ----------------------------------------------

HEALTH = Path(__file__).parents[2] / "scripts" / "ktp-data-server-health.sh"


def _health_leg(stamp: Path, age: float | None) -> list[str]:
    text = HEALTH.read_text(encoding="utf-8")
    begin, end = "# >>> ktp-credential-carrier-purge", "# <<< ktp-credential-carrier-purge"
    leg = text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]
    ceiling = text.split('CARRIER_PURGE_STALE_SEC="${CARRIER_PURGE_STALE_SEC:-', 1)[1].split("}", 1)[0]
    if age is not None:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text("")
        t = time.time() - age
        os.utime(stamp, (t, t))
    r = subprocess.run(["bash", "-c", "down=()\n" + leg + '\nprintf "%s\\n" "${down[@]}"\n'],
                       capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, CARRIER_PURGE_STAMP=str(stamp),
                                CARRIER_PURGE_STALE_SEC=ceiling))
    assert r.returncode == 0, r.stderr
    return [l for l in r.stdout.splitlines() if l]


def test_health_flags_a_purge_that_never_succeeded(tmp_path: Path):
    assert _health_leg(tmp_path / "s", None) == ["ktp-credential-carrier-purge-stamp=absent"]


def test_health_flags_a_purge_that_stopped(tmp_path: Path):
    assert _health_leg(tmp_path / "s", 9 * 86400) == ["ktp-credential-carrier-purge=stale"]


def test_control_a_week_old_stamp_is_quiet(tmp_path: Path):
    assert _health_leg(tmp_path / "s", 7 * 86400) == []
