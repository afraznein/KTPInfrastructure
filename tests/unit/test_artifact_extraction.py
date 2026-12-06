"""Artifact extraction fails loudly, and check-artifacts reads every stamp.

A leftover extract container or a failed `docker cp` used to be a warning, so
`make refresh` stamped a fresh SOURCE_SHA over artifacts it never extracted.
These cases run scripts/extract-artifact.sh and the Makefile against a fake
`docker` on PATH, so no Docker daemon is needed.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXTRACT = ROOT / "scripts" / "extract-artifact.sh"
MAKEFILE = ROOT / "Makefile"

BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs a POSIX bash")

# A docker stand-in: images are directories under $FAKE/images/<name>, a
# container is a file naming its image, and FAKE_FAIL=<verb> makes that verb fail.
FAKE_DOCKER = r'''#!/usr/bin/env bash
set -u
state="$FAKE"
verb=$1; shift
[ "${FAKE_FAIL:-}" = "$verb" ] && { echo "fake docker: $verb failed" >&2; exit 1; }
case "$verb" in
  rm)
    [ "$1" = "-f" ] && shift
    for c in "$@"; do rm -f "$state/containers/$c"; done ;;
  create)
    [ "$1" = "--name" ] || exit 64
    name=$2 image=$3
    [ -e "$state/containers/$name" ] && { echo "name in use" >&2; exit 1; }
    [ -d "$state/images/$image" ] || { echo "no such image" >&2; exit 1; }
    echo "$image" > "$state/containers/$name"; echo "$name" ;;
  cp)
    src=$1 dest=$2
    name=${src%%:*} path=${src#*:}
    [ -f "$state/containers/$name" ] || exit 1
    image=$(cat "$state/containers/$name")
    cp -r "$state/images/$image$path" "$dest" ;;
  *) exit 64 ;;
esac
'''


@pytest.fixture
def fake(tmp_path):
    state = tmp_path / "docker"
    (state / "containers").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_bytes(FAKE_DOCKER.encode())
    docker.chmod(0o755)

    def image(name, files):
        base = state / "images" / name / "output" / "engine"
        base.mkdir(parents=True)
        for fn, body in files.items():
            (base / fn).write_text(body)

    env = dict(os.environ, FAKE=str(state), PATH="%s:%s" % (bindir, os.environ["PATH"]))
    return {"state": state, "image": image, "env": env, "tmp": tmp_path}


def run_extract(fake, image, dest, **extra):
    env = dict(fake["env"], **extra)
    return subprocess.run([BASH, str(EXTRACT), "ktp-extract-rehlds", image, "/output/engine/.",
                           str(dest)], capture_output=True, text=True, env=env)


@needs_bash
def test_a_leftover_container_is_replaced_not_copied_from(fake):
    fake["image"]("old:1", {"engine_i486.so": "OLD"})
    fake["image"]("new:2", {"engine_i486.so": "NEW"})
    (fake["state"] / "containers" / "ktp-extract-rehlds").write_text("old:1")
    dest = fake["tmp"] / "out"
    r = run_extract(fake, "new:2", dest)
    assert r.returncode == 0, r.stderr
    assert (dest / "engine_i486.so").read_text() == "NEW"
    assert not (fake["state"] / "containers" / "ktp-extract-rehlds").exists()


@needs_bash
@pytest.mark.parametrize("verb", ["create", "cp"])
def test_a_failed_create_or_copy_fails_and_leaves_no_container(fake, verb):
    fake["image"]("new:2", {"engine_i486.so": "NEW"})
    r = run_extract(fake, "new:2", fake["tmp"] / "out", FAKE_FAIL=verb)
    assert r.returncode != 0
    assert "ERROR" in r.stderr
    assert not (fake["state"] / "containers" / "ktp-extract-rehlds").exists()


@needs_bash
def test_a_missing_image_fails(fake):
    r = run_extract(fake, "never-built:0", fake["tmp"] / "out")
    assert r.returncode != 0


def test_makefile_never_downgrades_an_extraction_failure():
    mk = MAKEFILE.read_text(encoding="utf-8")
    assert "Could not extract" not in mk
    assert not re.search(r"docker (create|cp)\b", mk)
    assert mk.count("scripts/extract-artifact.sh") == 10


def test_refresh_extracts_before_it_stamps():
    mk = MAKEFILE.read_text(encoding="utf-8")
    body = mk[mk.index("\nrefresh:"):mk.index("\nrefresh-local:")]
    assert body.index("extract-artifacts") < body.index("SOURCE_SHA")


def test_check_artifacts_reads_all_four_stamps():
    mk = MAKEFILE.read_text(encoding="utf-8")
    body = mk[mk.index("\ncheck-artifacts:"):mk.index("# Start local game server(s)")]
    for pair in ("KTPAMXX:ktpamx/SOURCE_SHA", "KTPReHLDS:engine/SOURCE_SHA",
                 "KTPReAPI:ktpamx/SOURCE_SHA_reapi", "KTPAmxxCurl:ktpamx/SOURCE_SHA_curl"):
        assert pair in body


@needs_bash
@pytest.mark.skipif(shutil.which("make") is None or shutil.which("git") is None,
                    reason="needs make and git")
def test_check_artifacts_warns_for_a_stale_non_amxx_stamp(tmp_path):
    root = tmp_path / "proj"
    repo = root / "KTPReAPI"
    repo.mkdir(parents=True)
    genv = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=genv)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"],
                   check=True, env=genv)
    latest = tmp_path / "latest"
    (latest / "ktpamx").mkdir(parents=True)
    (latest / "ktpamx" / "SOURCE_SHA_reapi").write_text("0" * 40 + "\n")
    r = subprocess.run(["make", "-s", "-C", str(ROOT), "check-artifacts",
                        "ARTIFACTS_LATEST=%s" % latest, "KTP_PROJECT_ROOT=%s" % root],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "KTPReAPI artifacts are stale" in r.stdout
    assert "no SOURCE_SHA stamps" not in r.stdout


@needs_bash
@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_make_deploy_refuses_and_points_at_the_wave_tooling():
    r = subprocess.run(["make", "-s", "-C", str(ROOT), "deploy"], capture_output=True, text=True)
    assert r.returncode != 0
    assert "stage-wave.py" in r.stdout


def test_builder_inputs_are_pinned():
    amxx = (ROOT / "build" / "amxx" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^ARG AMBUILD_COMMIT=[0-9a-f]{40}$", amxx, re.M)
    assert "git clone --depth 1 https://github.com/alliedmodders/ambuild" not in amxx
    base = (ROOT / "build" / "base" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM ubuntu:22\.04@sha256:[0-9a-f]{64}$", base, re.M)


def test_gamedata_copy_is_required_and_checked():
    amxx = (ROOT / "build" / "amxx" / "Dockerfile").read_text(encoding="utf-8")
    line = next(l for l in amxx.splitlines() if "addons/ktpamx/data/*" in l)
    assert "|| true" not in line
    assert "/output/ktpamx/data/gamedata" in amxx


def run_publish(dated, latest):
    return subprocess.run(["make", "-s", "-C", str(ROOT), "publish-latest",
                           "ARTIFACTS_DIR=%s" % dated, "ARTIFACTS_LATEST=%s" % latest],
                          capture_output=True, text=True)


def put(base, files):
    for rel, body in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)


@needs_bash
@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_publish_latest_prunes_only_what_a_rebuilt_image_dropped(tmp_path):
    dated, latest = tmp_path / "dated", tmp_path / "latest"
    put(latest, {
        "engine/engine_i486.so": "OLD", "engine/dropped.so": "OLD",
        "engine/.extracted-by-ktp-extract-rehlds": "dropped.so\nengine_i486.so\n",
        "engine/SOURCE_SHA": "a\n",
        "ktpamx/modules/reapi_ktp_i386.so": "R",
        "ktpamx/modules/.extracted-by-ktp-extract-reapi": "reapi_ktp_i386.so\n",
        "ktpamx/modules/curl_ktp_i386.so": "C1", "ktpamx/modules/old_curl.so": "C1",
        "ktpamx/modules/.extracted-by-ktp-extract-curl": "curl_ktp_i386.so\nold_curl.so\n",
        "plugins/x.amxx": "P", "plugins/.extracted-by-ktp-extract-plugins": "x.amxx\n",
    })
    put(dated, {
        "engine/engine_i486.so": "NEW",
        "engine/.extracted-by-ktp-extract-rehlds": "engine_i486.so\n",
        "ktpamx/modules/curl_ktp_i386.so": "C2",
        "ktpamx/modules/.extracted-by-ktp-extract-curl": "curl_ktp_i386.so\n",
    })
    r = run_publish(dated, latest)
    assert r.returncode == 0, r.stderr
    assert (latest / "engine/engine_i486.so").read_text() == "NEW"
    assert not (latest / "engine/dropped.so").exists()
    assert not (latest / "ktpamx/modules/old_curl.so").exists()
    assert (latest / "ktpamx/modules/curl_ktp_i386.so").read_text() == "C2"
    assert (latest / "ktpamx/modules/.extracted-by-ktp-extract-curl").read_text() == \
        "curl_ktp_i386.so\n"
    # The other image in the shared directory, a component not rebuilt, and an
    # unmanifested stamp all stay.
    assert (latest / "ktpamx/modules/reapi_ktp_i386.so").read_text() == "R"
    assert (latest / "plugins/x.amxx").read_text() == "P"
    assert (latest / "engine/SOURCE_SHA").read_text() == "a\n"


@needs_bash
@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_publish_latest_never_removes_outside_latest(tmp_path):
    dated, latest = tmp_path / "dated", tmp_path / "latest"
    outside = tmp_path / "outside.so"
    outside.write_text("keep")
    put(latest, {"engine/.extracted-by-ktp-extract-rehlds": "../../outside.so\n%s\n" % outside})
    put(dated, {"engine/a.so": "A", "engine/.extracted-by-ktp-extract-rehlds": "a.so\n"})
    r = run_publish(dated, latest)
    assert r.returncode == 0, r.stderr
    assert outside.read_text() == "keep"
    assert (latest / "engine/a.so").read_text() == "A"
