"""Which workflow may run on which self-hosted runner on the data server.

Labels are not a security boundary on a personal-account repo, so this does not
stop a pull request naming `ktp-ops`. It stops a reviewed change from quietly
putting a root-only job back on the runner pull requests reach, or a
pull-request trigger onto a root runner's workflow.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"

OPS_WORKFLOWS = {"fleet-audit.yml", "report-regeneration.yml"}
PR_TRIGGERS = {"pull_request", "pull_request_target"}


def _triggers(text: str) -> set[str]:
    block = re.search(r"^on:\n((?:  .*\n|\n)+?)^\S", text, re.MULTILINE)
    assert block, "expected a block-form on: mapping"
    return set(re.findall(r"^  (\w+):", block.group(1), re.MULTILINE))


_GITHUB_HOSTED = re.compile(r"^(ubuntu|windows|macos)-")
_NOT_LABELS = {"self-hosted", "group", "labels"}


def _runs_on_values(text: str) -> list[str]:
    """Each `runs-on:` value with any lines nested under it, in every YAML spelling."""
    lines = text.split("\n")
    values = []
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)runs-on:(.*)$", line)
        if not m:
            continue
        indent, value = len(m.group(1)), [m.group(2)]
        for nxt in lines[i + 1:]:
            if not nxt.strip():
                continue
            if len(nxt) - len(nxt.lstrip()) <= indent:
                break
            value.append(nxt)
        values.append("\n".join(value))
    return values


def _self_hosted_labels(text: str) -> list[str]:
    """Every runner label a job asks for that is not a GitHub-hosted image."""
    labels = []
    for value in _runs_on_values(text):
        value = re.sub(r"\s#.*", "", value)
        # Tokenised, so a fromJSON('["self-hosted", "x"]') literal yields its labels.
        quoted = [t for e in re.findall(r"\$\{\{(.*?)\}\}", value, re.S)
                  for q in re.findall(r"'([^']+)'", e)
                  for t in re.findall(r"[A-Za-z0-9_.-]+", q)]
        value = re.sub(r"\$\{\{.*?\}\}", " ", value, flags=re.S)
        for tok in re.findall(r"[A-Za-z0-9_.-]+", value) + quoted:
            if tok not in _NOT_LABELS and not _GITHUB_HOSTED.match(tok):
                labels.append(tok)
    return labels


def test_the_label_parser_sees_every_spelling_of_runs_on() -> None:
    spellings = {
        "flow list": "    runs-on: [self-hosted, ktp-ops]\n",
        "flow list, third label": "    runs-on: [self-hosted, linux, ktp-ops]\n",
        "block list": "    runs-on:\n      - self-hosted\n      - ktp-ops\n    steps: []\n",
        "scalar": "    runs-on: ktp-ops\n",
        "quoted scalar": '    runs-on: "ktp-ops"\n',
        "group mapping": "    runs-on:\n      group: data\n      labels: [ktp-ops]\n",
        "expression": "    runs-on: ${{ inputs.x && 'ktp-ops' || 'ubuntu-latest' }}\n",
        "fromJSON list": "    runs-on: ${{ inputs.x && 'ubuntu-latest' || fromJSON('[\"self-hosted\", \"ktp-ops\"]') }}\n",
    }
    for name, text in spellings.items():
        assert "ktp-ops" in _self_hosted_labels(text), name
    assert _self_hosted_labels("    runs-on: ubuntu-latest\n") == []
    assert _self_hosted_labels("    runs-on: ubuntu-latest  # not ktp-ops\n") == []


def _all() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(WORKFLOWS.glob("*.yml"))}


def test_the_parsers_see_the_workflows() -> None:
    wfs = _all()
    assert "pull_request" in _triggers(wfs["tier2-integration.yml"])
    assert _self_hosted_labels(wfs["tier2-integration.yml"]) == ["ktp-tier2"]
    assert _triggers(wfs["fleet-audit.yml"])


def test_ops_workflows_run_only_on_the_ops_runner() -> None:
    wfs = _all()
    for name in OPS_WORKFLOWS:
        labels = _self_hosted_labels(wfs[name])
        assert labels and set(labels) == {"ktp-ops"}, (name, labels)


def test_no_pull_request_workflow_uses_the_ops_runner() -> None:
    for name, text in _all().items():
        if _triggers(text) & PR_TRIGGERS:
            assert "ktp-ops" not in _self_hosted_labels(text), name


def test_ops_workflows_have_no_pull_request_trigger() -> None:
    wfs = _all()
    for name in OPS_WORKFLOWS:
        assert not (_triggers(wfs[name]) & PR_TRIGGERS), name


def test_only_tier2_integration_uses_the_tier2_runner() -> None:
    users = sorted(n for n, t in _all().items() if "ktp-tier2" in _self_hosted_labels(t))
    assert users == ["tier2-integration.yml"], users
