"""coordination-check-reusable.yml: slug extraction, the open-status allow-list, and
what the gate may print.

The slug and status blocks are EXTRACTED from the workflow by marker and run under
bash, so the test cannot pass while the shipped gate says something else.
"""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

WF = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows" / "coordination-check-reusable.yml"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

needs_bash = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


def block(name):
    begin, end = "# --- BEGIN %s ---" % name, "# --- END %s ---" % name
    text = WF.read_text(encoding="utf-8")
    assert text.count(begin) == 1 and text.count(end) == 1, "%s markers moved or were duplicated" % name
    return text.split(begin, 1)[1].split(end, 1)[0]


def run_block(name, env, tail):
    p = subprocess.run([BASH, "-c", "set -e\n" + block(name) + tail], capture_output=True,
                       text=True, env=dict(os.environ, **env))
    return p.returncode, p.stdout


def slug_of(body):
    rc, out = run_block("slug", {"PR_BODY": body}, '\nprintf "SLUG=%s\n" "$SLUG"\n')
    m = re.search(r"^SLUG=(.*)$", out, re.M)
    return (m.group(1) if rc == 0 and m else None), out


@needs_bash
@pytest.mark.parametrize("body", [
    "Summary\n\nCoordination-Workstream: maintenance\n",
    "Summary\r\n\r\nCoordination-Workstream: maintenance\r\n",
    "Coordination-Workstream: maintenance   \n",
    "Coordination-Workstream: maintenance",
])
def test_a_valid_slug_comes_out_clean(body):
    assert slug_of(body)[0] == "maintenance"


@needs_bash
@pytest.mark.parametrize("body", [
    "Coordination-Workstream: ../NEIN-DEPLOY\n",
    "Coordination-Workstream: $(id)\n",
    "Coordination-Workstream: Maintenance\n",
    "Coordination-Workstream: `maintenance`\n",
    "Coordination-Workstream: infra x\n",
    "Coordination-Workstream: -leading\n",
    "no trailer at all\n",
    "",
])
def test_anything_but_a_plain_slug_is_refused(body):
    slug, out = slug_of(body)
    assert slug is None
    assert "::error::" in out
    assert "id)" not in out and "NEIN" not in out, "the refusal must not echo the value"


def status_verdict(tmp_path, status_line, newline="\n"):
    state = tmp_path / "s.md"
    head = ["---", "slug: x"] + ([status_line] if status_line is not None else []) + \
           ["superseded_by: secret-successor-name", "---", "# x"]
    state.write_bytes((newline.join(head) + newline).encode())
    rc, out = run_block("status", {"STATE_PATH": str(state).replace("\\", "/"), "SLUG": "x"}, "\n")
    return rc, out


@needs_bash
@pytest.mark.parametrize("line", ["status: active", "status: paused"])
def test_open_statuses_pass(tmp_path, line):
    assert status_verdict(tmp_path, line)[0] == 0


@needs_bash
@pytest.mark.parametrize("line", ["status: done", "status: superseded", "status: closed",
                                  "status: Done", "status: archived"])
def test_every_other_status_blocks(tmp_path, line):
    rc, out = status_verdict(tmp_path, line)
    assert rc != 0 and "::error::" in out
    assert "secret-successor-name" not in out


@needs_bash
@pytest.mark.parametrize("line", [None, "status:", "status:   "])
def test_a_missing_or_empty_status_blocks_with_its_own_message(tmp_path, line):
    rc, out = status_verdict(tmp_path, line)
    assert rc != 0 and "no readable status: line" in out
    assert "secret-successor-name" not in out


def run_steps():
    """Every `run:` body in the workflow, as text."""
    text = WF.read_text(encoding="utf-8")
    bodies, cur = [], None
    for line in text.split("\n"):
        if re.match(r"^ {8}run: \|", line):
            cur = []
            bodies.append(cur)
            continue
        if cur is not None:
            if line.strip() and not line.startswith(" " * 10):
                cur = None
            else:
                cur.append(line)
    return ["\n".join(b) for b in bodies]


def test_no_expression_is_expanded_inside_a_shell_body():
    bodies = run_steps()
    assert len(bodies) >= 5, "control: the run bodies were found"
    for b in bodies:
        assert "${{" not in b, "pass values through env:, never ${{ }} inside run:"


def test_errors_never_echo_private_state():
    errors = [l for b in run_steps() for l in b.split("\n") if "::error::" in l]
    assert len(errors) >= 10, "control: the error lines were found"
    for l in errors:
        for private in ("$blocked_by", "$succ", "$ref", "${ref"):
            assert private not in l, l
