"""tests/hltv_gate/gate-harness.sh must not count a wrapper that never ran as one
that exited.

126 (not executable) and 127 (not found) are non-zero, and the harness once
scored any non-zero, non-timeout status as the gate firing. A wrapper checked out
644 then passed `wedged` and `wrongport` without executing a line.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2] / "tests" / "hltv_gate" / "gate-harness.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(
    shutil.which(BASH) is None or not sys.platform.startswith("linux")
    or shutil.which("ss") is None or shutil.which("timeout") is None,
    reason="needs Linux bash with ss and timeout")


def _run(wrapper):
    return subprocess.run([BASH, HARNESS.as_posix(), str(wrapper)], capture_output=True,
                          text=True, env=dict(os.environ, GRACE="2"), timeout=120)


def test_a_wrapper_that_is_not_executable_aborts(tmp_path):
    w = tmp_path / "wrapper.sh"
    w.write_text("#!/bin/bash\nexit 75\n", encoding="utf-8", newline="\n")
    w.chmod(0o644)
    p = _run(w)
    assert p.returncode == 2, p.stdout
    assert "not executable" in p.stdout


def test_a_wrapper_that_exits_127_fails_the_exit_cases(tmp_path):
    w = tmp_path / "wrapper.sh"
    w.write_text("#!/bin/bash\nexec /nonexistent/hltv-binary\n", encoding="utf-8",
                 newline="\n")
    w.chmod(0o755)
    p = _run(w)
    assert p.returncode != 0
    for case in ("wedged", "wrongport"):
        line = next(l for l in p.stdout.splitlines() if l.startswith(case))
        assert "rc=127" in line and line.rstrip().endswith("FAIL"), line
