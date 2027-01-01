"""preflight must not present a skipped Tier 2 run as a passed one."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "tier2-integration.yml"

_spec = importlib.util.spec_from_file_location("_preflight_under_test", REPO / "scripts" / "preflight.py")
preflight = importlib.util.module_from_spec(_spec)
sys.modules["_preflight_under_test"] = preflight
_spec.loader.exec_module(preflight)


@pytest.fixture
def gh(monkeypatch):
    def install(jobs):
        def run(cmd, cwd=None):
            if cmd[0] == "git":
                out = "a" * 40
            elif cmd[:3] == ["gh", "run", "list"]:
                out = json.dumps([{"name": "Tier 2 Integration", "status": "completed", "conclusion": "success",
                                   "url": "https://github.com/o/r/actions/runs/42", "headSha": "a" * 40}])
            else:
                assert cmd[:4] == ["gh", "run", "view", "42"]
                if jobs is None:
                    raise subprocess.CalledProcessError(1, cmd, stderr="boom")
                out = json.dumps({"jobs": [{"name": n} for n in jobs]})
            return subprocess.CompletedProcess(cmd, 0, out, "")
        monkeypatch.setattr(preflight, "_run", run)
    return install


@pytest.mark.parametrize("jobs,said", [
    (["Tier 2 relevance", "integration (not run)"], "NOT RUN"),
    (None, "could not tell"),
])
def test_a_green_run_without_the_suite_is_named(gh, capsys, jobs, said):
    gh(jobs)
    assert len(preflight.assert_ci_passing(".")) == 1
    assert said in capsys.readouterr().err


def test_a_real_run_adds_nothing(gh, capsys):
    gh(["Tier 2 relevance", "integration"])
    preflight.assert_ci_passing(".")
    assert "Tier 2" not in capsys.readouterr().err


def test_the_name_matches_the_workflow():
    assert "'integration (not run)'" in WORKFLOW.read_text(encoding="utf-8")
