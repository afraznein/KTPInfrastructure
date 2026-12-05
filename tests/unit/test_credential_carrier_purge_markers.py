"""ktp-credential-carrier-purge.sh: its completion markers can fail, and a failed delete is not a delete.

`find` ran in a process substitution whose status nobody read, so a sweep killed
partway still printed SWEEP_COMPLETE and PURGE_COMPLETE; and `rm` failing still
counted the file as purged. `find` and `rm` are wrapped by stubs on PATH.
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

FIND = """#!/usr/bin/env bash
"$REAL_FIND" "$@"
rc=$?
[ -n "${FAKE_FIND_RC:-}" ] && exit "$FAKE_FIND_RC"
exit $rc
"""

RM = """#!/usr/bin/env bash
for a in "$@"; do
  case "$a" in *"${FAKE_RM_FAIL:-//none//}"*) echo "rm: cannot remove '$a'" >&2; exit 1 ;; esac
done
exec "$REAL_RM" "$@"
"""


def _old(path: Path, days: int = 200) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n")
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
    return path


def _run(tmp: Path, scan: Path, **extra) -> subprocess.CompletedProcess:
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    for name, body in (("find", FIND), ("rm", RM)):
        f = bindir / name
        f.write_text(body, encoding="utf-8", newline="\n")
        f.chmod(0o755)
    protected = tmp / "protected"
    protected.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        PATH="%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]),
        REAL_FIND=shutil.which("find"), REAL_RM=shutil.which("rm"),
        DRY_RUN="0", CTIME_DAYS="off",
        PROTECTED_DIR=str(protected), SCAN_DIRS=str(scan),
        ROLLBACK_PIN_PARENT=str(tmp / "root"),
        STAMP_FILE=str(tmp / "state" / "last-complete"),
    )
    env.update(extra)
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True,
                          env=env, timeout=60)


def test_a_clean_run_deletes_marks_complete_and_stamps(tmp_path: Path):
    carrier = _old(tmp_path / "scan" / "a.cfg.bak-20260101")
    p = _run(tmp_path, tmp_path / "scan")
    assert p.returncode == 0, p.stdout + p.stderr
    assert not carrier.exists()
    assert "SWEEP_COMPLETE" in p.stdout and "PURGE_COMPLETE" in p.stdout
    assert (tmp_path / "state" / "last-complete").exists()


def test_a_failed_find_is_not_a_complete_sweep(tmp_path: Path):
    _old(tmp_path / "scan" / "a.cfg.bak-20260101")
    p = _run(tmp_path, tmp_path / "scan", FAKE_FIND_RC="1")
    assert p.returncode == 1
    assert "SWEEP_INCOMPLETE" in p.stdout and "find exit 1" in p.stdout
    assert "SWEEP_COMPLETE" not in p.stdout and "PURGE_COMPLETE" not in p.stdout
    assert not (tmp_path / "state" / "last-complete").exists()


def test_a_failed_delete_is_counted_as_failed_not_purged(tmp_path: Path):
    stuck = _old(tmp_path / "scan" / "stuck.cfg.bak-20260101")
    p = _run(tmp_path, tmp_path / "scan", FAKE_RM_FAIL="stuck.cfg.bak")
    assert p.returncode == 1
    assert stuck.exists()
    assert "FAILED to delete" in p.stdout
    assert "0 file(s), 0 bytes, 1 failed" in p.stdout
    assert "PURGE_COMPLETE" not in p.stdout
    assert not (tmp_path / "state" / "last-complete").exists()


def test_a_dry_run_never_stamps(tmp_path: Path):
    _old(tmp_path / "scan" / "a.cfg.bak-20260101")
    p = _run(tmp_path, tmp_path / "scan", DRY_RUN="1")
    assert p.returncode == 0
    assert "PURGE_COMPLETE" in p.stdout
    assert not (tmp_path / "state" / "last-complete").exists()
