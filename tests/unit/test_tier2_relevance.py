"""`scripts/tier2_relevance.py` and its wiring into tier2-integration.yml.

The decision lets a PR's required `integration` check pass on a hosted runner,
so every error here has to land on "run": a wrong skip merges a Tier 2
regression green, a wrong run only costs queue time.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "tier2_relevance.py"
WORKFLOW = REPO / ".github" / "workflows" / "tier2-integration.yml"

_spec = importlib.util.spec_from_file_location("tier2_relevance", SCRIPT)
rel = importlib.util.module_from_spec(_spec)
sys.modules["tier2_relevance"] = rel
_spec.loader.exec_module(rel)

GIT = shutil.which("git")


# ── the decision ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("paths", [
    ["sites/lan-web/app.py"],
    ["sites/wsdod-lan-2026/index.html", "sites/lan-web/tests/test_x.py"],
    ["docs/runbooks/X.md", "CHANGELOG.md", "changelog.d/123.md"],
    ["scripts/stage-wave.py", "config/online/dodserver.cfg.example"],
    ["tests/unit/test_something.py", "tests/config_parse/test_y.py"],
    [".github/workflows/config-tests.yml"],
])
def test_changes_tier2_cannot_see_skip(paths):
    assert rel.decide(paths) == (False, [])


@pytest.mark.parametrize("path", [
    "tests/integration/test_match_flow_spine.py",
    "tests/integration/witness/KTPWitness.sma",
    "tests/integration/skip_baseline.json",
    "tests/smoke/rcon.py",
    "tests/smoke/fixtures/test_server.cfg",
    "tests/source_anchors.py",
    "tests/__init__.py",
    ".github/workflows/tier2-integration.yml",
    "scripts/tier2_relevance.py",
    "scripts/tier2_skip_baseline.py",
    "scripts/tier2-require-sha.sh",
    "scripts/tier2-select-tree.sh",
    "scripts/amxx_version.py",
    "scripts/runner_manifest.py",
    "scripts/post-tier2-result.py",
    "scripts/stage-runner.py",
    "conftest.py",
    "pyproject.toml",
])
def test_one_relevant_file_among_many_runs(path):
    run, hits = rel.decide(["docs/a.md", path, "sites/lan-web/b.py"])
    assert run and hits == [path]


def test_an_empty_diff_runs():
    assert rel.decide([]) == (True, [])
    assert rel.decide(["", "  "]) == (True, [])


def test_prefixes_do_not_match_lookalike_directories():
    assert not rel.relevant("tests/integration_old/x.py")
    assert not rel.relevant("docs/tests/integration/x.md")
    assert rel.relevant("tests\\integration\\x.py")


# ── the relevant set covers what the workflow and the suite actually read ────

def _workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_every_script_the_workflow_names_is_relevant():
    # Comments name scripts the workflow only describes (the heartbeat cron).
    code = "\n".join(l for l in _workflow_text().splitlines() if not l.lstrip().startswith("#"))
    named = set(re.findall(r"scripts/[A-Za-z0-9_.-]+\.(?:py|sh)", code))
    assert named, "found no scripts/ references; the scan is blind"
    assert sorted(p for p in named if not rel.relevant(p)) == []


def test_the_module_the_workflow_imports_by_name_is_relevant():
    imported = re.findall(r"import (\w+); print\(\1\.", _workflow_text())
    assert imported == ["amxx_version"], imported
    assert rel.relevant(f"scripts/{imported[0]}.py")


def test_every_repo_module_the_suite_imports_is_relevant():
    scripts = {p.stem for p in (REPO / "scripts").glob("*.py")}
    missing = []
    seen_any = False
    for py in sorted((REPO / "tests" / "integration").glob("*.py")):
        for mod in re.findall(r"^\s*(?:from|import)\s+([\w.]+)", py.read_text(encoding="utf-8"), re.M):
            top = mod.split(".")[0]
            if top in scripts:
                seen_any = True
                if not rel.relevant(f"scripts/{top}.py"):
                    missing.append(f"{py.name}: scripts/{top}.py")
            elif mod.startswith("tests."):
                seen_any = True
                path = mod.replace(".", "/") + ".py"
                if (REPO / path).is_file() and not rel.relevant(path):
                    missing.append(f"{py.name}: {path}")
    assert seen_any, "no repo-module import found; the scan is blind"
    assert missing == []


# ── the CLI against a real repository ────────────────────────────────────────

def _git(repo: Path, *args: str) -> str:
    return subprocess.run([GIT, "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    if GIT is None:
        pytest.skip("needs git")
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / "tests" / "integration").mkdir(parents=True)
    (r / "tests" / "integration" / "helper.py").write_text("X = 1\n" * 20, encoding="utf-8")
    (r / "docs").mkdir()
    (r / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "base")
    return r


def _cli(repo: Path, base: str, head: str, out: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--base", base, "--head", head,
                           "--github-output", str(out)],
                          cwd=repo, capture_output=True, text=True)


def test_cli_docs_only_writes_skip(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "docs" / "a.md").write_text("b\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "docs")
    out = tmp_path / "out"
    r = _cli(repo, base, _git(repo, "rev-parse", "HEAD"), out)
    assert r.returncode == 0, r.stderr
    assert out.read_text(encoding="utf-8") == "skip_tier2=1\n"


def test_cli_moving_a_file_out_of_the_suite_runs(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "mv", "tests/integration/helper.py", "docs/helper.py")
    _git(repo, "commit", "-qm", "move")
    out = tmp_path / "out"
    r = _cli(repo, base, _git(repo, "rev-parse", "HEAD"), out)
    assert r.returncode == 0, r.stderr
    assert not out.exists(), "a rename out of tests/integration must not skip"
    assert "tests/integration/helper.py" in r.stdout


def test_cli_an_unresolvable_sha_runs_rather_than_failing(repo, tmp_path):
    out = tmp_path / "out"
    r = _cli(repo, "0" * 40, _git(repo, "rev-parse", "HEAD"), out)
    assert r.returncode == 0
    assert not out.exists()
    assert "running Tier 2" in r.stdout


def test_cli_diffs_against_the_merge_base_not_the_moved_base(repo, tmp_path):
    fork = _git(repo, "rev-parse", "HEAD")
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(repo, "checkout", "-qb", "pr")
    (repo / "docs" / "a.md").write_text("pr\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "pr docs")
    head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", branch)
    (repo / "tests" / "integration" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "main moved the suite")
    base = _git(repo, "rev-parse", "HEAD")
    assert base != fork
    out = tmp_path / "out"
    r = _cli(repo, base, head, out)
    assert r.returncode == 0, r.stderr
    assert out.read_text(encoding="utf-8") == "skip_tier2=1\n"


# ── wiring ───────────────────────────────────────────────────────────────────

def _job(name: str) -> str:
    text = _workflow_text()
    m = re.search(rf"^  {name}:\n((?:    .*\n|\n)+)", text, re.M)
    assert m, name
    return m.group(1)


def test_the_relevance_job_is_hosted():
    assert re.search(r"^    runs-on: ubuntu-latest$", _job("changes"), re.M)


def test_integration_leaves_the_self_hosted_runner_only_on_an_explicit_skip():
    job = _job("integration")
    m = re.search(r"^    runs-on: (.+)$", job, re.M)
    assert m
    assert m.group(1) == ("${{ needs.changes.outputs.skip_tier2 && 'ubuntu-latest' "
                          "|| fromJSON('[\"self-hosted\", \"ktp-tier2\"]') }}")


def test_a_failed_relevance_job_cannot_skip_the_required_check():
    job = _job("integration")
    assert "    needs: changes\n" in job
    cond = re.search(r"^    if: >-\n((?:      .*\n)+)", job, re.M)
    assert cond and "!cancelled()" in cond.group(1)
    step = job.split("      - name: Decide whether to run the suite\n", 1)[1].split("      - name:", 1)[0]
    assert '"${{ needs.changes.result }}" = "success"' in step
    assert '"${{ needs.changes.outputs.skip_tier2 }}" = "1"' in step
    assert step.index('echo "run=0"') < step.index('echo "run=1"')


def test_every_integration_step_after_the_decision_is_gated():
    body = _job("integration").split("\n    steps:\n", 1)[1]
    steps = re.split(r"^      - name: ", body, flags=re.M)[1:]
    names = [s.split("\n", 1)[0] for s in steps]
    assert names[:2] == ["Refuse to run as root", "Decide whether to run the suite"]
    ungated = [s.split("\n", 1)[0] for s in steps[2:] if "steps.changes.outputs.run == '1'" not in s]
    assert ungated == []


def test_pr_runs_cancel_each_other_and_nothing_else_does():
    text = _workflow_text()
    m = re.search(r"^concurrency:\n  group: (.+)\n  cancel-in-progress: (.+)\n", text, re.M)
    assert m
    assert "github.event.pull_request.number" in m.group(1) and "github.run_id" in m.group(1)
    assert m.group(2) == "${{ github.event_name == 'pull_request' }}"
