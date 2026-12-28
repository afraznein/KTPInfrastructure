"""fleet-audit.yml posts to Discord when the run itself fails.

The notice path is triage -> issue -> notify, so a collect job that died or could
not reach the fleet went red on GitHub and posted nothing: a broken audit read as
a quiet week. The `alert` job closes that. Its `if:` is evaluated here against
the job results each case produces, and `test_control_without_the_job` proves the
checks reject the workflow as it was before the job existed.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "fleet-audit.yml"
NEEDS = ("collect", "triage", "notify", "promote")


def _job(text: str, name: str) -> str | None:
    m = re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", text, re.M | re.S)
    return m.group(1) if m else None


def _condition(job: str) -> str:
    m = re.search(r"^    if: >-\n((?:      .*\n)+)", job, re.M)
    assert m, "alert has no folded if: block"
    return " ".join(line.strip() for line in m.group(1).splitlines())


def _evaluate(cond: str, results: dict[str, str], event: str, dry_run) -> bool:
    """The subset of GitHub's expression syntax the condition uses, nothing more."""
    expr = cond
    expr = expr.replace("always()", "True")
    expr = re.sub(r"contains\(needs\.\*\.result, '(\w+)'\)",
                  lambda m: repr(m.group(1) in results.values()), expr)
    expr = re.sub(r"needs\.(\w+)\.result", lambda m: repr(results[m.group(1)]), expr)
    expr = expr.replace("github.event_name", repr(event))
    expr = expr.replace("inputs.dry_run", repr(dry_run))
    expr = re.sub(r"\bfalse\b", "False", expr)
    expr = re.sub(r"\btrue\b", "True", expr)
    expr = expr.replace("&&", " and ").replace("||", " or ")
    leftover = re.sub(r"'[^']*'|True|False|None|and|or|==|!=|[()\s]", "", expr)
    assert leftover == "", f"unhandled expression text: {leftover!r}"
    return bool(eval(expr, {"__builtins__": {}}))  # noqa: S307 -- built from the workflow only


def _results(**over: str) -> dict[str, str]:
    base = dict(collect="success", triage="skipped", notify="skipped", promote="success")
    base.update(over)
    return base


CASES = [
    # (results, event, dry_run, should_post)
    (_results(), "schedule", None, False),  # clean week: notice skipped, nothing to say
    (_results(triage="success", notify="success"), "schedule", None, False),
    (_results(collect="failure", promote="skipped"), "schedule", None, True),
    (_results(collect="cancelled", promote="skipped"), "schedule", None, True),
    (_results(triage="failure", promote="skipped"), "schedule", None, True),
    (_results(triage="success", notify="failure", promote="skipped"), "schedule", None, True),
    (_results(promote="failure"), "schedule", None, True),
    # The news was posted but the baselines did not advance, so next week repeats it.
    (_results(triage="success", notify="success", promote="failure"), "schedule", None, True),
    (_results(triage="success", notify="success", promote="cancelled"), "schedule", None, True),
    (_results(collect="failure", promote="skipped"), "workflow_dispatch", True, False),
    (_results(collect="failure", promote="skipped"), "workflow_dispatch", False, True),
]


def _problems(text: str) -> list[str]:
    job = _job(text, "alert")
    if job is None:
        return ["no alert job"]
    problems = []
    m = re.search(r"^    needs: \[(.*?)\]", job, re.M)
    if not m or {n.strip() for n in m.group(1).split(",")} != set(NEEDS):
        problems.append("alert does not wait on every job")
    if "ktp-ops" not in job:
        problems.append("alert is not on the ops runner that holds audit.env")
    if ". /etc/ktp/audit.env" not in job or "X-Relay-Auth: $KTP_RELAY_SECRET" not in job:
        problems.append("alert does not use notify's relay path")
    if "actions/runs/${{ github.run_id }}" not in job:
        problems.append("alert does not name the run")
    if "fleet-audit-state.sh" in job:
        problems.append("alert touches audit state")
    if re.search(r"set -\w*x|echo[^\n]*KTP_RELAY_SECRET", job):
        problems.append("alert could print the relay secret")
    cond = _condition(job)
    for results, event, dry_run, want in CASES:
        if _evaluate(cond, results, event, dry_run) != want:
            problems.append(f"{results} {event} dry_run={dry_run}: expected post={want}")
    return problems


def test_the_workflow_alerts_on_a_failed_run():
    assert _problems(WORKFLOW.read_text(encoding="utf-8")) == []


def test_control_without_the_job():
    text = WORKFLOW.read_text(encoding="utf-8")
    pre = re.sub(r"\n  alert:\n.*?(?=\n  \S|\Z)", "\n", text, flags=re.S)
    assert _problems(pre) == ["no alert job"]


@pytest.mark.parametrize("cond, wrong", [
    # failure() alone misses a cancelled (timed-out) collect.
    ("failure()", "collect': 'cancelled"),
    # Staying quiet once notify posted hides a promote that failed after it.
    ("always() && (github.event_name == 'schedule' || inputs.dry_run == false)"
     " && needs.notify.result != 'success' && (contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled'))",
     "notify': 'success', 'promote': 'failure"),
])
def test_control_weaker_conditions_are_rejected(cond, wrong):
    text = WORKFLOW.read_text(encoding="utf-8")
    job = _job(text, "alert")
    folded = re.search(r"^    if: >-\n((?:      .*\n)+)", job, re.M).group(0)
    weak = text.replace(folded, f"    if: >-\n      {cond}\n")
    if cond == "failure()":
        # Approximate GitHub's failure(): true when any needed job failed.
        weak = weak.replace("failure()", "contains(needs.*.result, 'failure')")
    assert any(wrong in p for p in _problems(weak))
