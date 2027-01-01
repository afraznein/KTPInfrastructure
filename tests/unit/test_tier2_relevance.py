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
    ["sites/wsdod/index.html", "sites/lan-web/tests/test_x.py"],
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


# ── a push to main ───────────────────────────────────────────────────────────

def _push(repo: Path, out: Path, before: str, after: str | None = None, forced: str = "false"):
    return subprocess.run([sys.executable, str(SCRIPT), "--push", "--base", before, "--head",
                           _git(repo, "rev-parse", "HEAD") if after is None else after,
                           "--forced", forced, "--github-output", str(out)],
                          cwd=repo, capture_output=True, text=True)


def _commit(repo: Path, path: str, text: str) -> str:
    (repo / path).write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", path)
    return _git(repo, "rev-parse", "HEAD")


def _land(repo: Path, *changes: tuple[str, str]) -> str:
    """Merge a branch holding one commit per change; returns the tip before the merge."""
    before = _git(repo, "rev-parse", "HEAD")
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(repo, "checkout", "-qb", "feature")
    for path, text in changes:
        _commit(repo, path, text)
    _git(repo, "checkout", "-q", branch)
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge", "feature")
    _git(repo, "branch", "-qD", "feature")
    return before


def _ran(r, out: Path, why: str) -> None:
    assert r.returncode == 0, r.stderr
    assert not out.exists(), out.read_text(encoding="utf-8")
    assert why in r.stdout, r.stdout


def test_push_of_one_unrelated_commit_skips(repo, tmp_path):
    before = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "docs/a.md", "b\n")
    out = tmp_path / "out"
    assert _push(repo, out, before).returncode == 0
    assert out.read_text(encoding="utf-8") == "skip_tier2=1\n"


def test_push_of_a_merge_holding_one_unrelated_commit_skips(repo, tmp_path):
    before = _land(repo, ("docs/a.md", "b\n"))
    out = tmp_path / "out"
    assert _push(repo, out, before).returncode == 0
    assert out.read_text(encoding="utf-8") == "skip_tier2=1\n"


def test_push_of_a_branch_that_was_updated_from_main_skips(repo, tmp_path):
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(repo, "checkout", "-qb", "feature")
    _commit(repo, "docs/a.md", "b\n")
    _git(repo, "checkout", "-q", branch)
    before = _commit(repo, "tests/integration/helper.py", "X = 3\n")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "-m", "update from main", branch)
    _git(repo, "checkout", "-q", branch)
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge", "feature")
    out = tmp_path / "out"
    assert _push(repo, out, before).returncode == 0
    assert out.read_text(encoding="utf-8") == "skip_tier2=1\n"


def test_push_of_a_merge_touching_the_suite_runs(repo, tmp_path):
    before = _land(repo, ("tests/integration/helper.py", "X = 2\n"))
    out = tmp_path / "out"
    _ran(_push(repo, out, before), out, "Tier 2 relevant")


def test_push_of_a_merge_holding_several_commits_runs(repo, tmp_path):
    before = _land(repo, ("docs/a.md", "b\n"), ("docs/b.md", "c\n"))
    out = tmp_path / "out"
    _ran(_push(repo, out, before), out, "lands 2 commits")


def test_push_of_several_merges_at_once_runs(repo, tmp_path):
    before = _land(repo, ("docs/a.md", "b\n"))
    _land(repo, ("docs/b.md", "c\n"))
    out = tmp_path / "out"
    _ran(_push(repo, out, before), out, "not one step")


def test_first_push_runs(repo, tmp_path):
    out = tmp_path / "out"
    _ran(_push(repo, out, "0" * 40), out, "no earlier commit")
    _ran(_push(repo, out, ""), out, "no earlier commit")


def test_force_push_runs_even_when_it_looks_like_one_step(repo, tmp_path):
    before = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "docs/a.md", "b\n")
    out = tmp_path / "out"
    _ran(_push(repo, out, before, forced="true"), out, "force push")


def test_a_rewritten_history_runs_without_the_forced_flag(repo, tmp_path):
    before = _commit(repo, "docs/a.md", "b\n")
    _git(repo, "reset", "-q", "--hard", "HEAD~1")
    _commit(repo, "docs/a.md", "c\n")
    out = tmp_path / "out"
    _ran(_push(repo, out, before, forced=""), out, "not one step")


def test_push_with_an_unreadable_commit_runs(repo, tmp_path):
    out = tmp_path / "out"
    _ran(_push(repo, out, "1" * 40, after="2" * 40), out, "running Tier 2")


def test_push_outside_a_repository_runs(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    out = tmp_path / "out"
    _ran(_push(empty, out, "1" * 40, after="2" * 40), out, "running Tier 2")


# ── what the workflow does with the answer, per event ────────────────────────

def _evaluate(expr: str, event: str, skip: str, run_id: str) -> str:
    """Evaluate one of this file's `${{ }}` strings. Python's and/or return operands as GitHub's do."""
    ref = "refs/pull/7/merge" if event == "pull_request" else "refs/heads/main"

    def one(m):
        code = m.group(1).replace("&&", " and ").replace("||", " or ")
        for name, value in {"needs.changes.outputs.skip_tier2": skip, "github.event_name": event,
                            "github.run_id": run_id, "github.ref": ref, "matrix.target_ref": "main"}.items():
            code = re.sub(re.escape(name) + r"(?![\w.])", repr(value), code)
        return str(eval(code, {"__builtins__": {}}, {  # noqa: S307 -- text from this repo
            "format": lambda f, *a: f.format(*a), "fromJSON": lambda s: s}))

    return re.sub(r"\$\{\{(.+?)\}\}", one, expr)


def _line(pattern: str) -> str:
    m = re.search(pattern, _job("integration"), re.M)
    assert m, pattern
    return m.group(1)


def _shape(event: str, skip: str, run_id: str = "100") -> tuple[str, str, str]:
    return tuple(_evaluate(_line(p), event, skip, run_id) for p in
                 (r"^    name: (.+)$", r"^    runs-on: (.+)$", r"^      group: (.+)$"))


SELF_HOSTED = '["self-hosted", "ktp-tier2"]'
NIGHTLY_GROUP = "tier2-refs/heads/main-main"


def test_the_nightly_keeps_its_name_runner_and_group():
    assert _shape("schedule", "") == ("integration (main)", SELF_HOSTED, NIGHTLY_GROUP)


def test_a_skipped_push_shares_no_group_with_the_nightly_or_another_push():
    name, runner, group = _shape("push", "1", "100")
    assert runner == "ubuntu-latest"
    assert name == "integration (not run)"
    assert group != NIGHTLY_GROUP
    assert group != _shape("push", "1", "101")[2]


def test_a_push_with_no_answer_runs_on_the_real_runner_in_the_shared_group():
    assert _shape("push", "") == ("integration", SELF_HOSTED, NIGHTLY_GROUP)


@pytest.mark.parametrize("skip,runner", [("1", "ubuntu-latest"), ("", SELF_HOSTED)])
def test_a_pull_request_always_reports_the_required_context(skip, runner):
    assert _shape("pull_request", skip) == ("integration", runner, "tier2-refs/pull/7/merge-main")


def test_the_push_step_passes_the_event_and_only_runs_on_push():
    job = _job("changes")
    step = job.split("      - name: Decide (push)\n", 1)[1]
    assert "        if: github.event_name == 'push'\n" in step
    for part in ("--push", "github.event.before", "github.event.after", "github.event.forced"):
        assert part in step
    assert "steps.decide.outputs.skip_tier2 || steps.decide_push.outputs.skip_tier2" in job


def test_a_skipped_run_writes_no_heartbeat_marker():
    step = _job("integration").split("      - name: Record Tier 2 last-run marker", 1)[1]
    cond = re.search(r"^        if: >-\n((?:          .*\n)+)", step, re.M)
    assert cond and "steps.changes.outputs.run == '1' &&" in cond.group(1)
    assert "tier2-last-run.json" in step
