"""Small CI and build fixes: the Tier 2 marker, the AMXX image copies, artifact
extraction, the coordination gate's host keys, and the stragglers.

Each case reads the shipped file, or runs the shipped script against stubs.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / ".github" / "workflows"
BASH = os.environ.get("KTP_TEST_BASH", "bash")


def _steps(path, job):
    return yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"][job]["steps"]


# -- Tier 2 heartbeat marker --

def _marker_if():
    wf = yaml.safe_load((WF / "tier2-integration.yml").read_text(encoding="utf-8"))
    for job in wf["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name", "").startswith("Record Tier 2 last-run marker"):
                return step["if"]
    raise AssertionError("the marker step is gone")


def test_only_mains_push_and_nightly_write_the_tier2_marker():
    cond = _marker_if()
    assert "github.ref == 'refs/heads/main'" in cond
    assert "github.event_name == 'push'" in cond and "github.event_name == 'schedule'" in cond
    assert "!= 'pull_request'" not in cond, "a manual run from any branch would still stamp"


def test_tier2_no_longer_names_the_retired_branch():
    wf = yaml.safe_load((WF / "tier2-integration.yml").read_text(encoding="utf-8"))
    on = wf.get("on", wf.get(True))
    assert on["pull_request"]["branches"] == ["main"]


# -- AMXX image --

def test_optional_module_copies_cannot_swallow_a_required_copy():
    text = (ROOT / "build" / "amxx" / "Dockerfile").read_text(encoding="utf-8")
    bare = [ln for ln in text.splitlines()
            if "|| true" in ln and not ln.lstrip().startswith("#")
            and not re.search(r"\{[^}]*\|\| true; \}", ln)]
    assert bare == [], bare
    assert "ktpamx_i386.so" in text and "dodx_ktp_i386.so" in text


@pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")
def test_grouped_true_keeps_a_failed_required_copy_fatal():
    bad = "false && { false || true; } && echo REACHED"
    old = "false && false || true && echo REACHED"
    assert subprocess.run([BASH, "-c", bad], capture_output=True, text=True).stdout == ""
    assert subprocess.run([BASH, "-c", old], capture_output=True, text=True).stdout.strip() == "REACHED"


# -- artifact extraction --

DOCKER = """#!/usr/bin/env bash
case "$1" in
  rm|create) exit 0 ;;
  cp) src="${2#*:}"; cp -a "$FAKE_IMAGE$src" "$3" ;;
esac
"""


def _extract(tmp_path, name, image_files, dest):
    img = tmp_path / ("img-" + name)
    if img.exists():
        shutil.rmtree(img)
    (img / "out").mkdir(parents=True)
    for rel in image_files:
        f = img / "out" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(rel, encoding="utf-8")
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "docker").write_text(DOCKER, encoding="utf-8", newline="\n")
    (bindir / "docker").chmod(0o755)
    env = dict(os.environ, PATH="%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]),
               FAKE_IMAGE=str(img))
    p = subprocess.run([BASH, str(ROOT / "scripts" / "extract-artifact.sh"), name, "img:1",
                        "/out/.", str(dest)], capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr


needs_linux_bash = pytest.mark.skipif(shutil.which(BASH) is None or os.name == "nt",
                                      reason="needs bash with GNU tools")


@needs_linux_bash
def test_a_file_dropped_from_the_image_leaves_the_artifacts(tmp_path):
    dest = tmp_path / "artifacts" / "modules"
    _extract(tmp_path, "amxx", ["a.so", "b.so"], dest)
    (dest / "SOURCE_SHA").write_text("x")
    _extract(tmp_path, "amxx", ["a.so"], dest)
    assert (dest / "a.so").exists()
    assert not (dest / "b.so").exists()
    assert (dest / "SOURCE_SHA").exists(), "files the image never delivered are left alone"
    assert not [p for p in dest.iterdir() if p.name.startswith(".extract-")]


@needs_linux_bash
def test_a_shared_directory_keeps_the_other_images_files(tmp_path):
    dest = tmp_path / "artifacts" / "modules"
    _extract(tmp_path, "reapi", ["reapi.so"], dest)
    _extract(tmp_path, "curl", ["curl.so"], dest)
    _extract(tmp_path, "curl", ["curl.so"], dest)
    assert (dest / "reapi.so").exists() and (dest / "curl.so").exists()


# -- coordination gate --

def test_the_coordination_gate_pins_githubs_host_keys():
    text = (WF / "coordination-check-reusable.yml").read_text(encoding="utf-8")
    assert "ssh-keyscan" not in text
    for kind in ("ssh-ed25519", "ecdsa-sha2-nistp256", "ssh-rsa"):
        assert re.search(r"^\s*github\.com %s AAAA" % kind, text, re.M), kind


# -- stragglers --

def test_no_workflow_on_a_hosted_runner_uses_checkout_v4():
    left = []
    for wf in sorted(WF.glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        if "actions/checkout@v4" in text and "tier2-integration" not in wf.name:
            left.append(wf.name)
    assert left == []


def test_the_icon_notes_no_longer_name_the_retired_support_docroot():
    assert "support.ktpdod.com" not in (ROOT / "sites" / "icons" / "make-icons.py").read_text(
        encoding="utf-8")
