"""Deleting jobs read DRY_RUN as `= "1"`, so DRY_RUN=true or DRY_RUN=yes deleted for real.

Each now accepts only 0 or 1 and refuses anything else before it reads or deletes a file.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
JOBS = ["ktp-credential-carrier-purge.sh", "ktp-demo-cleanup-auto.sh", "ktp-ac-retention.sh"]

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt",
                                reason="needs a POSIX bash")


def _run(tmp_path, job, value):
    missing = tmp_path / "nothing-here"
    env = dict(os.environ, DRY_RUN=value, DEMOS_DIR=str(missing), SCAN_DIRS=str(missing),
               PATH="%s:%s" % (tmp_path, os.environ["PATH"]))
    # Any tool reached after the guard would record itself here.
    for tool in ("mysql", "systemctl", "find", "rm"):
        stub = tmp_path / tool
        stub.write_text('#!/bin/sh\necho "%s" >> "%s/reached"\nexit 1\n' % (tool, tmp_path),
                        newline="\n")
        stub.chmod(0o755)
    return subprocess.run(["bash", str(SCRIPTS / job)], capture_output=True, text=True,
                          env=env, timeout=60)


@pytest.mark.parametrize("job", JOBS)
@pytest.mark.parametrize("value", ["true", "yes", "on", " 1", "01"])
def test_anything_but_0_or_1_is_refused_before_any_work(tmp_path, job, value):
    r = _run(tmp_path, job, value)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "refusing" in r.stderr
    assert not (tmp_path / "reached").exists()


@pytest.mark.parametrize("job", JOBS)
def test_control_dry_run_1_gets_past_the_guard(tmp_path, job):
    r = _run(tmp_path, job, "1")
    assert "refusing" not in r.stderr
    assert r.returncode != 2 or "DRY_RUN must be" not in r.stderr
