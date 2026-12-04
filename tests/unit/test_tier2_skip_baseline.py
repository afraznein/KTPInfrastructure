"""`scripts/tier2_skip_baseline.py`: a Tier 2 skip nobody checked in fails the run.

Before this, a skipped integration test read as a pass in the job result, the
last-run marker and the heartbeat, so a case that stopped running (an owed
staging step, a fixture path that no longer resolves) looked exactly like one
that passed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.source_anchors import HASH, assert_in_order, code_text

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "tier2_skip_baseline.py"
POSTER = REPO / "scripts" / "post-tier2-result.py"
BASELINE = REPO / "tests" / "integration" / "skip_baseline.json"
WORKFLOW = REPO / ".github" / "workflows" / "tier2-integration.yml"
README = REPO / "tests" / "integration" / "README.md"

KNOWN = "tests/integration/test_a.py::test_known_skip"
NEW = "tests/integration/test_a.py::test_new_skip"
PASSING = "tests/integration/test_a.py::test_passes"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses resolves annotations through it
    spec.loader.exec_module(mod)
    return mod


sb = _load(SCRIPT, "_ktp_tier2_skip_baseline")


def _write(tmp_path: Path, skipped: list[str], passed: list[str], baseline: dict[str, str],
           skipped_count: int | None = None) -> tuple[Path, Path]:
    report = tmp_path / "tier2-report.json"
    report.write_text(json.dumps({
        "passed": len(passed),
        "skipped": len(skipped) if skipped_count is None else skipped_count,
        "skipped_tests": [{"nodeid": n, "reason": "because"} for n in skipped],
        "passed_tests": passed,
    }), encoding="utf-8")
    base = tmp_path / "skip_baseline.json"
    base.write_text(json.dumps({"skips": [{"nodeid": n, "reason": r} for n, r in baseline.items()]}),
                    encoding="utf-8")
    return report, base


def _run(report: Path, base: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--report", str(report),
                           "--baseline", str(base), *extra],
                          capture_output=True, text=True, timeout=60)


# ── comparison ────────────────────────────────────────────────────────────

def test_new_skip_fails(tmp_path):
    report, base = _write(tmp_path, [KNOWN, NEW], [PASSING], {KNOWN: "decided"})
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_UNBASELINED, proc.stdout
    assert f"::error::Skipped but not in the skip baseline: {NEW}" in proc.stdout
    assert KNOWN not in [l.split(": ", 1)[-1] for l in proc.stdout.splitlines() if "::error::" in l]


def test_known_skip_passes(tmp_path):
    report, base = _write(tmp_path, [KNOWN], [PASSING], {KNOWN: "decided"})
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_OK, proc.stdout
    assert "::error::" not in proc.stdout
    assert "Every skip is baselined." in proc.stdout


def test_baselined_skip_that_now_passes_is_reported_not_failed(tmp_path):
    report, base = _write(tmp_path, [], [PASSING, KNOWN], {KNOWN: "decided"})
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_OK, proc.stdout
    assert f"::notice::Baselined skip now PASSES; remove it from the baseline: {KNOWN}" in proc.stdout


def test_baselined_skip_that_is_gone_is_reported_not_failed(tmp_path):
    report, base = _write(tmp_path, [], [PASSING], {KNOWN: "decided"})
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_OK, proc.stdout
    assert "did not skip and did not pass" in proc.stdout and KNOWN in proc.stdout


def test_compare_splits_the_three_outcomes():
    v = sb.compare({KNOWN: "r", PASSING: "r", "x::gone": "r"}, {KNOWN: "", NEW: ""}, {PASSING})
    assert (v.unbaselined, v.now_passing, v.not_skipped) == ([NEW], [PASSING], ["x::gone"])
    assert not v.ok


# ── unreadable inputs never pass ─────────────────────────────────────────

def test_baseline_entry_without_reason_is_refused(tmp_path):
    report, base = _write(tmp_path, [KNOWN], [], {KNOWN: "  "})
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_UNREADABLE
    assert "has no reason" in proc.stdout


def test_report_without_lists_is_refused(tmp_path):
    report, base = _write(tmp_path, [], [], {KNOWN: "decided"})
    report.write_text(json.dumps({"passed": 3, "skipped": 0}), encoding="utf-8")
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_UNREADABLE


def test_partial_skip_list_is_refused(tmp_path):
    report, base = _write(tmp_path, [KNOWN], [], {KNOWN: "decided"}, skipped_count=2)
    proc = _run(report, base)
    assert proc.returncode == sb.EXIT_UNREADABLE
    assert "partial list" in proc.stdout


def test_missing_report_is_refused(tmp_path):
    _, base = _write(tmp_path, [], [], {})
    proc = _run(tmp_path / "absent.json", base)
    assert proc.returncode == sb.EXIT_UNREADABLE


# ── the embed cannot read green while the job is red ──────────────────────

def test_annotated_report_turns_the_embed_red(tmp_path):
    report, base = _write(tmp_path, [NEW], [PASSING], {})
    assert _run(report, base, "--annotate-report").returncode == sb.EXIT_UNBASELINED
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["unbaselined_skips"] == [NEW]
    poster = _load(POSTER, "_ktp_post_tier2_result")
    data.update(failed=0, errors=0)
    assert poster.color_for(data) == poster.KTP_RED
    assert "RED" in poster.title_for(data)
    assert NEW in poster.failures_field(data)["value"]
    data["unbaselined_skips"] = []
    assert poster.color_for(data) == poster.KTP_GREEN


# ── the real conftest records what the checker reads ──────────────────────

def test_conftest_report_feeds_the_checker(tmp_path):
    """Runs the integration conftest as a plugin over a throwaway suite, so the
    node ids and the skip count come from pytest itself, not from a hand-built
    report."""
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_s.py").write_text(
        "import pytest\n"
        "def test_ok():\n    pass\n"
        "@pytest.mark.skip(reason='marked')\n"
        "def test_marked():\n    pass\n"
        "def test_runtime():\n    pytest.skip('OWED: stage the build')\n"
        "@pytest.fixture\n"
        "def needs():\n    pytest.skip('fixture says no')\n"
        "def test_fixture(needs):\n    pass\n"
        "@pytest.mark.parametrize('p', ['a', 'b'])\n"
        "def test_param(p):\n    if p == 'b':\n        pytest.skip('param b')\n",
        encoding="utf-8")
    report = tmp_path / "tier2-report.json"
    env = dict(os.environ, KTP_TIER2_REPORT_PATH=str(report),
               PYTHONPATH=os.pathsep.join([str(REPO), os.environ.get("PYTHONPATH", "")]))
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "tests.integration.conftest", "--rootdir", str(suite), str(suite)],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(report.read_text(encoding="utf-8"))
    reasons = {e["nodeid"]: e["reason"] for e in data["skipped_tests"]}
    assert reasons == {
        "test_s.py::test_marked": "marked",
        "test_s.py::test_runtime": "OWED: stage the build",
        "test_s.py::test_fixture": "fixture says no",
        "test_s.py::test_param[b]": "param b",
    }
    assert sorted(data["passed_tests"]) == ["test_s.py::test_ok", "test_s.py::test_param[a]"]

    base = tmp_path / "skip_baseline.json"
    base.write_text(json.dumps({"skips": [{"nodeid": n, "reason": "decided"}
                                          for n in reasons if n != "test_s.py::test_runtime"]}),
                    encoding="utf-8")
    check = _run(report, base)
    assert check.returncode == sb.EXIT_UNBASELINED, check.stdout
    assert "::error::Skipped but not in the skip baseline: test_s.py::test_runtime" in check.stdout


# ── the checked-in baseline and its wiring ────────────────────────────────

def test_checked_in_baseline_is_valid():
    baseline = sb.load_baseline(BASELINE)
    for nodeid in baseline:
        path = REPO / nodeid.split("::", 1)[0]
        assert path.is_file(), f"baseline names a file that does not exist: {nodeid}"
        assert f"def {nodeid.split('::')[-1].split('[')[0]}(" in path.read_text(encoding="utf-8"), nodeid


def test_workflow_runs_the_check_inside_the_pytest_step():
    wf = code_text(WORKFLOW.read_text(encoding="utf-8"), HASH, WORKFLOW.name)
    step = wf.body("- name: Run Tier 2 integration suite", "- name: Upload Allure results (always)")
    assert "id: pytest" in step
    assert_in_order(step, "pytest tests/integration/", "|| rc=$?",
                    "scripts/tier2_skip_baseline.py", "tests/integration/skip_baseline.json",
                    "--annotate-report", "|| skip_rc=$?", 'exit "$rc"', 'exit "$skip_rc"')


def test_readme_tells_authors_to_baseline_a_new_skip():
    text = README.read_text(encoding="utf-8")
    assert "skip_baseline.json" in text and "same PR" in text
