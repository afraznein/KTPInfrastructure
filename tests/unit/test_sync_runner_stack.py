"""Unit tests for scripts/sync-runner-stack.py.

No SSH: only the pure half is exercised -- which files the tool would
overwrite on the Tier-2 runner, and which it refuses to touch. That split
is the whole safety property. Overwriting a KTP_TEST_MODE plugin with the
fleet's production build leaves a suite that cannot drive itself, and the
failure looks like a broken harness rather than a bad sync.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pytest.importorskip("paramiko", reason="sync-runner-stack imports paramiko at module scope")
sync = _load("sync_runner_stack", "sync-runner-stack.py")
drift = _load("ktp_tier2_stack_drift", "ktp-tier2-stack-drift.py")


def test_sync_set_covers_everything_the_tripwire_alerts_on():
    """The synced set is the alerted set, or the tripwire alerts on something
    nothing can fix -- which is exactly the gap this tool was written to close."""
    paths, _ = sync.sync_set()
    for path in drift.STACK_FILES + drift.PLUGINS_STRICT:
        assert path in paths


def test_test_mode_plugins_are_never_synced():
    paths, excluded = sync.sync_set()
    for path in drift.PLUGINS_TESTMODE:
        assert path in excluded
        assert path not in paths


def test_hud_observer_is_never_synced():
    """It is rebuilt from upstream by tier2-integration.yml on every run, so a
    copy from the fleet is overwritten within one run anyway -- and would mask
    the version the contract test asserts against in the meantime."""
    paths, excluded = sync.sync_set()
    hud = "dod/addons/ktpamx/plugins/KTPHudObserver.amxx"
    assert hud in excluded
    assert hud not in paths


def test_sync_and_excluded_are_disjoint():
    paths, excluded = sync.sync_set()
    assert not excluded.intersection(paths)


def test_no_duplicate_paths():
    """A path listed twice is copied twice, and the second copy's backup
    overwrites the first -- so the pre-sync artifact is silently lost."""
    paths, _ = sync.sync_set()
    assert len(paths) == len(set(paths))



# --- configs ------------------------------------------------------------------

CFG = "dod/addons/ktpamx/configs"


def test_a_drifted_mirrored_config_is_written():
    """The 2026-09-30 case: the fleet changed ktp_maps.ini, the runner held the
    old copy, and the heartbeat paged while --apply reported the runner synced."""
    write, skipped = sync.plan_config_sync(
        {"ktp_maps.ini": "da41"}, {"ktp_maps.ini": "ce14"}, CFG, drift.CONFIGS_RUNNER_LOCAL)
    assert write == [f"{CFG}/ktp_maps.ini"]
    assert skipped == []


def test_a_matching_config_is_not_written():
    write, skipped = sync.plan_config_sync(
        {"ktp_maps.ini": "da41"}, {"ktp_maps.ini": "da41"}, CFG, drift.CONFIGS_RUNNER_LOCAL)
    assert write == [] and skipped == []


def test_the_synced_configs_are_the_alerted_configs():
    """Whatever compute_config_drift reports for a drifted-in-place file, the
    planner writes; otherwise the alert names something no tool clears."""
    fleet = {"ktp_maps.ini": "a", "dodx.ini": "b", "amxx.cfg": "c", "ktp.ini": "d"}
    runner = {"ktp_maps.ini": "x", "dodx.ini": "b", "amxx.cfg": "y", "ktp.ini": "z"}
    alerted, _ = drift.compute_config_drift(
        fleet, "/runner", CFG, drift.CONFIGS_RUNNER_LOCAL,
        md5_fn=lambda path: runner[os.path.basename(path)], exists_fn=lambda path: True)
    write, _ = sync.plan_config_sync(fleet, runner, CFG, drift.CONFIGS_RUNNER_LOCAL)
    assert sorted(a[0] for a in alerted) == sorted(write)
    assert f"{CFG}/ktp.ini" in write


def test_ktp_ini_is_not_exempt():
    """Its match_password is handed to every captain on request, so exempting the
    whole file protected nothing and left its other setting uncompared. Asserted
    here so re-adding the entry fails rather than quietly reopening the gap."""
    assert "ktp.ini" not in drift.CONFIGS_RUNNER_LOCAL
    assert "hud_observer.cfg" in drift.CONFIGS_RUNNER_LOCAL   # control: dict was read


def test_a_config_the_runner_lacks_is_skipped_without_the_flag():
    """Adding a file is the judgement call: a new fleet config may carry a
    credential that belongs in the allowlist instead."""
    write, skipped = sync.plan_config_sync({"new.ini": "a"}, {}, CFG, drift.CONFIGS_RUNNER_LOCAL)
    assert write == []
    assert skipped == [f"{CFG}/new.ini"]
    write, skipped = sync.plan_config_sync({"new.ini": "a"}, {}, CFG, drift.CONFIGS_RUNNER_LOCAL,
                                           add_missing=True)
    assert write == [f"{CFG}/new.ini"] and skipped == []


@pytest.mark.parametrize("add_missing", [False, True])
def test_runner_local_configs_are_never_written(add_missing):
    """hud_observer.cfg is absent from the runner ON PURPOSE; restoring it points
    the harness at the live HUD ingest with the live key. No flag may bring it,
    or any other allowlisted config, across."""
    assert "hud_observer.cfg" in drift.CONFIGS_RUNNER_LOCAL
    fleet = {name: "fleet" for name in drift.CONFIGS_RUNNER_LOCAL}
    runner = {name: "runner" for name in drift.CONFIGS_RUNNER_LOCAL if name != "hud_observer.cfg"}
    write, skipped = sync.plan_config_sync(fleet, runner, CFG, drift.CONFIGS_RUNNER_LOCAL,
                                           add_missing=add_missing)
    assert write == [] and skipped == []


@pytest.mark.parametrize("runner", [{}, {"reservations.ini": "stale"}])
def test_reservations_ini_is_never_copied_to_the_runner(runner):
    """It holds live secrets. Before it was allowlisted, --add-missing-configs
    copied it, and a runner that already had one was updated with no flag."""
    write, skipped = sync.plan_config_sync(
        {"reservations.ini": "fleet"}, runner, CFG, drift.CONFIGS_RUNNER_LOCAL, add_missing=True)
    assert write == [] and skipped == []


@pytest.mark.parametrize("name", ["hud_observer.cfg-20260806", "reservations.ini.copy"])
@pytest.mark.parametrize("held", [False, True])
def test_a_copy_of_a_forbidden_config_is_never_written(name, held):
    """The drift checker's own definition, with a near miss that is still copied."""
    assert drift.is_forbidden_on_runner(name)
    near = "hud_observer_extra.cfg"
    write, skipped = sync.plan_config_sync(
        {name: "fleet", near: "fleet"}, {name: "stale"} if held else {}, CFG,
        drift.CONFIGS_RUNNER_LOCAL, add_missing=True)
    assert write == [f"{CFG}/{near}"] and skipped == []


def test_an_empty_config_listing_is_a_failed_probe(monkeypatch):
    class _Drift:
        @staticmethod
        def fetch_fleet_configs(ssh, root):
            return {}
    with pytest.raises(SystemExit):
        sync.list_configs(_Drift, object(), "/tree", "the runner")


# --- runner-idle guard --------------------------------------------------------

TREE = "/opt/ktp-tier2-runner/serverfiles"


def _probe(*procs, tree=TREE):
    return "\n".join([f"TREE\t{tree}"] + ["\t".join(p) for p in procs])


def test_relative_launch_from_inside_the_tree_is_busy():
    """The harness runs `./hlds_linux` with cwd=serverfiles, so the tree path is
    in no command line -- only exe and cwd carry it."""
    out = _probe(("4242", f"{TREE}/hlds_linux", TREE))
    assert len(sync.runner_processes(out)) == 1


def test_a_game_server_elsewhere_is_not_the_runner():
    home = "/home/dodserver/dod-27015/serverfiles"
    assert sync.runner_processes(_probe(("77", f"{home}/hlds_linux", home))) == []


def test_a_sibling_directory_sharing_the_prefix_is_not_the_tree():
    other = TREE + "-old"
    assert sync.runner_processes(_probe(("5", f"{other}/hlds_linux", other))) == []


def test_a_replaced_binary_still_mapped_is_busy():
    assert len(sync.runner_processes(_probe(("9", f"{TREE}/hlds_linux (deleted)", "?")))) == 1


def test_an_unreadable_process_counts_as_busy():
    assert len(sync.runner_processes(_probe(("9", "?", "?")))) == 1


def test_no_hlds_linux_is_idle(monkeypatch):
    monkeypatch.setattr(sync, "run", lambda ssh, cmd, timeout=120: (_probe(), ""))
    assert sync.check_runner_idle(object()) is None


def test_a_busy_runner_blocks_behind_the_override_flag(monkeypatch, capsys):
    out = _probe(("4242", f"{TREE}/hlds_linux", TREE))
    monkeypatch.setattr(sync, "run", lambda ssh, cmd, timeout=120: (out, ""))
    blocker = sync.check_runner_idle(object())
    assert blocker is not None and blocker[1] == "--ignore-running"
    assert "4242" in capsys.readouterr().out


def test_an_unanswered_probe_is_not_an_idle_runner(monkeypatch):
    """A dropped session returns empty output; read as "no processes", the guard
    would wave through exactly the case it cannot see."""
    monkeypatch.setattr(sync, "run", lambda ssh, cmd, timeout=120: ("", ""))
    blocker = sync.check_runner_idle(object())
    assert blocker is not None and "could not probe" in blocker[0]


def test_the_probe_resolves_processes_not_command_lines():
    probe = sync._IDLE_PROBE.format(tree=TREE)
    assert "/proc/$p/exe" in probe and "/proc/$p/cwd" in probe
    assert "pgrep -af" not in probe


def test_the_probe_sees_a_relative_launch_on_a_real_kernel(tmp_path):
    """End to end: a process named hlds_linux started as `./hlds_linux` from inside
    the tree -- the exact shape the old command-line match never saw."""
    import os
    import shutil
    import subprocess
    import time

    if not sys.platform.startswith("linux") or not shutil.which("pgrep") or not shutil.which("bash"):
        pytest.skip("needs Linux /proc, pgrep and bash")
    tree = tmp_path / "serverfiles"
    tree.mkdir()
    # A stand-in that is NOT a coreutils program. On ubuntu-26.04 /bin/sleep is a
    # multicall binary that dispatches on argv[0], so a copy named hlds_linux
    # exits with "unknown program" before the probe ever runs.
    shutil.copy(shutil.which("bash"), tree / "hlds_linux")
    # Two commands, not one: bash execs a lone command in place, which would
    # hand the pid to coreutils sleep and leave nothing named hlds_linux to find.
    proc = subprocess.Popen(["./hlds_linux", "-c", "sleep 30; exit 0"], cwd=tree)
    try:
        time.sleep(0.3)
        # Both assertions below read the probe's output, and the probe reports a
        # pid it cannot resolve as "? ?" -- so a corpse, or a process that exec'd
        # into something else, satisfies or breaks them for reasons that have
        # nothing to do with the probe. Establish the premise first.
        assert proc.poll() is None, "hlds_linux stand-in exited; the assertions below would read a zombie"
        exe = os.readlink(f"/proc/{proc.pid}/exe")
        assert exe.startswith(str(tree / "hlds_linux")), (
            f"stand-in is no longer the binary under test: /proc/{proc.pid}/exe is {exe}")
        probe = lambda t: subprocess.run(["bash", "-c", sync._IDLE_PROBE.format(tree=t)],
                                         capture_output=True, text=True).stdout
        out = probe(tree)
        assert any(f"pid {proc.pid} " in b for b in sync.runner_processes(out)), out
        elsewhere = probe(tmp_path / "elsewhere")
        assert not any(f"pid {proc.pid} " in b for b in sync.runner_processes(elsewhere)), elsewhere
    finally:
        proc.kill()
        proc.wait()
