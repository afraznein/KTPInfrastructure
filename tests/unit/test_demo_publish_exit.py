"""ktp-demo-publish.sh: an organizer failure still rebuilds the pages, then fails the run.

It logged the failure and exited 0, so a demo that was never filed reached no alert.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ktp-demo-publish.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or os.name == "nt" or not os.path.exists("/usr/bin/python3"),
    reason="needs bash and /usr/bin/python3")


def _run(tmp_path, organizer_rc, indexer_rc=0):
    org = tmp_path / "organize.sh"
    org.write_text("#!/bin/sh\nexit %d\n" % organizer_rc, newline="\n")
    org.chmod(0o755)
    idx = tmp_path / "indexes.py"
    idx.write_text("import pathlib, sys\npathlib.Path(%r).write_text('ran')\nsys.exit(%d)\n"
                   % (str(tmp_path / "indexed"), indexer_rc), newline="\n")
    env = dict(os.environ, ORGANIZER=str(org), INDEXER=str(idx),
               DOD_TOOLS=str(tmp_path / "absent"))
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env, timeout=60)


def test_an_organizer_failure_fails_the_run_after_the_pages_rebuild(tmp_path):
    r = _run(tmp_path, organizer_rc=1)
    assert (tmp_path / "indexed").exists(), "the pages were not rebuilt"
    assert r.returncode == 1, r.stdout
    assert "organizer did not file" in r.stdout


def test_control_a_clean_run_exits_0(tmp_path):
    r = _run(tmp_path, organizer_rc=0)
    assert r.returncode == 0, r.stdout
    assert (tmp_path / "indexed").exists()


def test_an_index_failure_still_fails(tmp_path):
    assert _run(tmp_path, organizer_rc=0, indexer_rc=1).returncode == 1
