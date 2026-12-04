"""Plugin state across map changes, driven through the real engine sequence.

Two KTPAMXX core changes are held only by source contracts and a stubbed unit
test, because nothing here ran the engine sequence they depend on:

  - KTPAMXX#202 moved the per-map clear of plugin-owned state (tasks, data
    handles, module hookchains) from SV_ActivateServer to SV_InactivateClients,
    so whatever a plugin creates in plugin_precache reaches its plugin_init.
    Before it, every map after the first lost its precache-time state.
  - KTPAMXX#203 kept a map change that runs INSIDE a task callback (a
    `map`/`changelevel` plus server_exec, the match-handler watchdog shape)
    from wiping the tasks the next map's plugin_init arms.

KTPWitness 1.9.0+ carries the probe: in plugin_precache it creates an Array,
sets a long task and registers an RH_SV_Rcon hook; in plugin_init it notes
whether that task is still there and arms a one-second task that writes
`probe_init_task_fired`. `amx_witness_probe_report` writes what survived, and
`amx_witness_task_mapchange` changes map from inside a task callback.

GATING. The behaviour cases need a runner core with both changes, which is
build 6070 or later. The runner mirrors the fleet (sync-runner-stack.py), so
until the fleet runs that core they SKIP and say which core they found. The
console-changelevel control is not gated: it passes on any core, so it proves
the probe and the map change work while the gated cases wait.
KTP_MAPCHANGE_PROBE_FORCE=1 runs the gated cases anyway; on an older core they
must fail, which is the negative control for the cases themselves.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from ._timing import scaled

MAP = "dod_anzio"
CORE_BUILD_WITH_PRECACHE_AND_TASK_FIXES = 6070


def _serverfiles() -> Path:
    p = os.environ.get("KTP_HLDS_SERVERFILES")
    if not p:
        pytest.skip("test requires KTP_HLDS_SERVERFILES for witness.jsonl read")
    return Path(p).resolve()


def _wait_row(sf: Path, predicate, *, after_count: int, timeout: float, what: str) -> dict:
    from .log_tail import read_witness_jsonl

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for row in read_witness_jsonl(sf)[after_count:]:
            if predicate(row):
                return row
        time.sleep(0.2)
    raise TimeoutError(f"no witness row for {what} within {timeout:.1f}s (after_count={after_count})")


def _wait_rcon(hlds) -> None:
    # A map load stalls rcon for a few seconds; wait it out rather than read a timeout as a fault.
    hlds.wait_ready(timeout=scaled(60.0), poll_interval=0.5)


def _report(hlds, sf: Path) -> dict:
    from .log_tail import witness_count

    # Any rcon reaching the server fires the precache-registered RH_SV_Rcon hook if it survived.
    hlds.rcon("echo ktp_probe_ping")
    before = witness_count(sf)
    hlds.rcon("amx_witness_probe_report")
    return _wait_row(sf, lambda r: r.get("event") == "probe_report",
                     after_count=before, timeout=scaled(10.0), what="probe_report")


def _core_build(report: dict) -> int:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", report.get("core") or "")
    assert m, f"could not read a core build number from the witness report: {report!r}"
    return int(m.group(4))


def _require_fixed_core(report: dict) -> None:
    build = _core_build(report)
    # Negative control: on an older core, forcing these cases on must make them fail.
    if os.environ.get("KTP_MAPCHANGE_PROBE_FORCE") == "1":
        return
    if build < CORE_BUILD_WITH_PRECACHE_AND_TASK_FIXES:
        pytest.skip(
            f"runner core is {report.get('core')!r} (build {build}); these cases need build "
            f"{CORE_BUILD_WITH_PRECACHE_AND_TASK_FIXES}+ (KTPAMXX#202 + #203). Re-sync the runner "
            "stack after the fleet activates that core."
        )


def _change_map_and_wait_init(hlds, sf: Path, trigger, seq_before: int) -> dict:
    from .log_tail import witness_count

    before = witness_count(sf)
    trigger()
    row = _wait_row(
        sf,
        lambda r: r.get("event") == "probe_init_task_fired" and r.get("seq", 0) > seq_before,
        after_count=before, timeout=scaled(60.0),
        what=f"probe_init_task_fired with seq > {seq_before}",
    )
    _wait_rcon(hlds)
    return row


def test_console_changelevel_control_fires_next_map_init_task(hlds):
    """Control, ungated: a console changelevel, issued outside any task, reaches the
    next map's plugin_init and its task fires. If this fails, the probe or the map
    change itself is broken, and the gated cases below would mean nothing."""
    sf = _serverfiles()
    start = _report(hlds, sf)
    row = _change_map_and_wait_init(hlds, sf, lambda: hlds.rcon(f"changelevel {MAP}"), start["seq"])
    assert row["seq"] == start["seq"] + 1, f"expected exactly one plugin_precache per map change: {start!r} -> {row!r}"
    assert row["map"] == MAP, row


def test_precache_state_survives_to_plugin_init_on_two_later_maps(hlds):
    """KTPAMXX#202: an Array, a task and an RH hook created in plugin_precache are all
    alive at plugin_init on map B and again on map C."""
    sf = _serverfiles()
    report = _report(hlds, sf)
    _require_fixed_core(report)

    seq = report["seq"]
    for label in ("map B", "map C"):
        _change_map_and_wait_init(hlds, sf, lambda: hlds.rcon(f"changelevel {MAP}"), seq)
        report = _report(hlds, sf)
        assert report["seq"] == seq + 1, f"{label}: expected one plugin_precache, got {report!r}"
        assert report["map"] == MAP, f"{label}: {report!r}"
        assert report["precache_task_at_init"] == 1, f"{label}: precache task gone by plugin_init: {report!r}"
        assert report["precache_task_now"] == 1, f"{label}: precache task gone after plugin_init: {report!r}"
        assert report["precache_array"] == 1, f"{label}: precache Array lost or changed: {report!r}"
        assert report["precache_rcon_hook_fires"] >= 1, f"{label}: precache RH_SV_Rcon hook never fired: {report!r}"
        seq = report["seq"]


@pytest.mark.parametrize("kind", ["map", "changelevel"])
def test_map_change_inside_task_keeps_next_map_init_task(hlds, kind):
    """KTPAMXX#203: a map change forced from inside a task callback must not wipe the
    task the next map's plugin_init arms. `map` is the watchdog's command."""
    from .log_tail import witness_count

    sf = _serverfiles()
    report = _report(hlds, sf)
    _require_fixed_core(report)

    before = witness_count(sf)
    hlds.rcon(f"amx_witness_task_mapchange {kind} {MAP}")
    fired = _wait_row(sf, lambda r: r.get("event") == "probe_mapchange_from_task",
                      after_count=before, timeout=scaled(10.0), what="probe_mapchange_from_task")
    assert fired["kind"] == kind and fired["seq"] == report["seq"], fired

    row = _wait_row(
        sf,
        lambda r: r.get("event") == "probe_init_task_fired" and r.get("seq", 0) > report["seq"],
        after_count=before, timeout=scaled(60.0),
        what=f"the next map's plugin_init task after a task-driven {kind}",
    )
    _wait_rcon(hlds)
    assert row["seq"] == report["seq"] + 1, f"expected one plugin_precache: {report!r} -> {row!r}"
    assert row["map"] == MAP, row
