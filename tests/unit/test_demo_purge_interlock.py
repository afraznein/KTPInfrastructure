"""ktp-demo-cleanup-auto.sh refuses to purge while any expected region is unread,
and ktp-organize-hltv-demos.sh says when a demo went unfiled.

The cleanup's interlock once iterated only the regions present in `last_read_ok`,
so after a state reset a host whose SSH never succeeded had no stamp, the check
printed OK, and the sweep purged that region's unrenamed match demos. These run
the shipped scripts under bash with a fake `systemctl` and a temp demos dir.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
CLEANUP = SCRIPTS / "ktp-demo-cleanup-auto.sh"
ORGANIZER = SCRIPTS / "ktp-organize-hltv-demos.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

needs_linux_bash = pytest.mark.skipif(
    shutil.which(BASH) is None or not sys.platform.startswith("linux"),
    reason="needs bash with GNU find/stat and python3")
needs_bash = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")

REGIONS = ["ATL", "CHI", "DAL", "DEN", "NY"]


def _cleanup(tmp_path, stamps, expected=None, extra_env=None, extra_state=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "systemctl").write_text("#!/bin/sh\necho active\n", encoding="utf-8",
                                       newline="\n")
    (bin_dir / "systemctl").chmod(0o755)
    demos = tmp_path / "dod"
    demos.mkdir(exist_ok=True)
    old = demos / "auto_ny1-2609091200-dod_anzio.dem"
    old.write_bytes(b"x")
    then = time.time() - 7 * 3600
    os.utime(old, (then, then))

    state = {"last_read_ok": stamps, "log_offsets": {}, "open_windows": []}
    if expected is not None:
        state["expected_regions"] = expected
    state.update(extra_state or {})
    (tmp_path / "state.json").write_text(json.dumps(state), encoding="utf-8")

    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               DEMOS_DIR=str(demos), RENAMER_STATE_FILE=str(tmp_path / "state.json"))
    env.update(extra_env or {})
    p = subprocess.run([BASH, CLEANUP.as_posix()], capture_output=True, text=True, env=env,
                       timeout=60)
    return p, old


@needs_linux_bash
def test_every_region_fresh_sweeps(tmp_path):
    now = int(time.time())
    p, old = _cleanup(tmp_path, {r: now for r in REGIONS})
    assert p.returncode == 0, p.stderr
    assert not old.exists(), "non-vacuity: with every region read, the sweep deletes"


@needs_linux_bash
def test_a_region_with_no_stamp_blocks_the_sweep(tmp_path):
    now = int(time.time())
    p, old = _cleanup(tmp_path, {r: now for r in REGIONS if r != "DEN"})
    assert old.exists(), "a never-read region's demos were purged"
    assert "STALE DEN" in p.stderr


@needs_linux_bash
def test_a_region_only_the_renamer_knows_also_blocks(tmp_path):
    now = int(time.time())
    p, old = _cleanup(tmp_path, {r: now for r in REGIONS}, expected=REGIONS + ["LAX"])
    assert old.exists()
    assert "STALE LAX" in p.stderr


@needs_linux_bash
def test_a_stale_stamp_still_blocks(tmp_path):
    stamps = {r: int(time.time()) for r in REGIONS}
    stamps["NY"] -= 7200
    p, old = _cleanup(tmp_path, stamps)
    assert old.exists()
    assert "STALE NY" in p.stderr


@needs_linux_bash
def test_a_day_the_renamer_has_not_caught_up_on_blocks(tmp_path):
    now = int(time.time())
    p, old = _cleanup(tmp_path, {r: now for r in REGIONS},
                      extra_state={"oldest_unread_log": "20260908"})
    assert old.exists(), "fresh stamps after an outage purged demos from the unread days"
    assert "UNREAD 20260908" in p.stderr


@needs_linux_bash
def test_a_null_unread_marker_still_sweeps(tmp_path):
    now = int(time.time())
    p, old = _cleanup(tmp_path, {r: now for r in REGIONS},
                      extra_state={"oldest_unread_log": None})
    assert p.returncode == 0, p.stderr
    assert not old.exists()


# -- the organizer's exit status --

def _organize(tmp_path, names, demo_dir=None):
    demos = tmp_path / "dod"
    demos.mkdir(exist_ok=True)
    for n in names:
        (demos / n).write_bytes(b"x")
    env = dict(os.environ, DEMO_DIR=str(demo_dir or demos),
               LOG_FILE=str(tmp_path / "organize.log"))
    return subprocess.run([BASH, ORGANIZER.as_posix(), "--dry-run"], capture_output=True,
                          text=True, env=env, timeout=60)


@needs_bash
def test_organizer_clean_run_exits_zero(tmp_path):
    p = _organize(tmp_path, ["auto_ny1-2609091200-dod_anzio.dem",
                             "12man_1.3-6704-NY1_h1-2609091200-dod_anzio.dem"])
    assert p.returncode == 0, p.stdout + p.stderr


@needs_bash
def test_organizer_an_unfiled_match_demo_is_a_finding(tmp_path):
    p = _organize(tmp_path, ["not-a-known-shape.dem"])
    assert p.returncode == 1, p.stdout + p.stderr
    assert "UNRECOGNIZED" in p.stdout


@needs_bash
def test_organizer_a_missing_directory_could_not_look(tmp_path):
    p = _organize(tmp_path, [], demo_dir=tmp_path / "absent")
    assert p.returncode == 2, p.stdout + p.stderr
