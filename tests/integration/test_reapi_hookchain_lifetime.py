"""ReAPI hookchain lifetime across real map changes.

Every ReAPI hookchain fix since `.367` was verified by reading only: nothing in
this suite ran a second map with a hook in place. KTPWitness 1.10.0 carries the
probe (see `witness/README.md`):

  - an `RH_SV_Rcon` handler registered in `plugin_precache` and another in
    `plugin_init`, each counting only rcons that carry a marker, so a handler
    left over from an earlier map shows up as a second hit for one rcon;
  - pre and post handlers on `RH_Host_Changelevel_f`, registered in `plugin_init`;
  - `amx_witness_set_mapname` / `amx_witness_restart` around `rh_set_mapname`.

Cases:

    init hook       -- after two map changes, one rcon reaches the plugin_init
                       handler exactly once. Ungated.
    precache hook   -- the same for the plugin_precache handler. Needs core
                       build 6070+ (KTPAMXX#202), like the map-change probe.
    changelevel post -- a changelevel that goes through runs the pre handler
                       once and the post handler never. Needs ReAPI .369+.
    set_mapname     -- rh_set_mapname, then a restart, reloads the real map
                       instead of trying to spawn the fake one. Needs ReAPI .369+.

The ReAPI version is read from `amx modules`; below `.369` those two cases SKIP
and name the version they found. KTP_REAPI_PROBE_FORCE=1 runs them anyway; on
an older module they must fail.
"""
from __future__ import annotations

import os
import warnings
from pathlib import Path

import pytest

from smoke.parse import normalise_module_name, parse_modules

from . import _stage_manifest
from ._timing import scaled
from .log_tail import read_witness_jsonl, witness_count
from .test_map_change_plugin_state import (
    MAP,
    _change_map_and_wait_init,
    _report,
    _require_fixed_core,
    _serverfiles,
    _wait_rcon,
    _wait_row,
)

REAPI_WITH_POST_SKIP_AND_MAPNAME_RESTORE = "5.29.0.369"
HOOK_ONCE_MARKER = "ktp_hook_once"
FAKE_MAP = "ktp_witness_nosuchmap"


def _reapi_version(hlds) -> str | None:
    for row in parse_modules(hlds.rcon("amx modules")):
        if normalise_module_name(row.name) == "reapi":
            return row.version
    return None


def _require_reapi_369(hlds) -> None:
    version = _reapi_version(hlds)
    assert version, "ReAPI is not in `amx modules`; the witness hooks need it"
    if os.environ.get("KTP_REAPI_PROBE_FORCE") == "1":
        return
    if _stage_manifest.as_tuple(version) < _stage_manifest.as_tuple(REAPI_WITH_POST_SKIP_AND_MAPNAME_RESTORE):
        pytest.skip(
            f"runner ReAPI is {version}; this case needs {REAPI_WITH_POST_SKIP_AND_MAPNAME_RESTORE}+ "
            "(post-loop skip and the extension-mode rh_set_mapname restore). Re-sync the "
            "runner stack after the fleet activates it."
        )


def _hook_report(hlds, sf: Path) -> dict:
    before = witness_count(sf)
    hlds.rcon("amx_witness_hook_report")
    return _wait_row(sf, lambda r: r.get("event") == "hook_report",
                     after_count=before, timeout=scaled(10.0), what="hook_report")


def _hits_for_one_rcon(hlds, sf: Path) -> dict:
    hlds.rcon("amx_witness_hook_reset")
    hlds.rcon(f"echo {HOOK_ONCE_MARKER}")
    return _hook_report(hlds, sf)


def _two_map_changes(hlds, sf: Path):
    """Yield the hook counts for one marked rcon on map B and then on map C."""
    seq = _report(hlds, sf)["seq"]
    for label in ("map B", "map C"):
        row = _change_map_and_wait_init(hlds, sf, lambda: hlds.rcon(f"changelevel {MAP}"), seq)
        assert row["seq"] == seq + 1, f"{label}: expected one plugin_precache: {row!r}"
        seq = row["seq"]
        yield label, _hits_for_one_rcon(hlds, sf)


def test_init_hook_fires_once_per_rcon_after_two_map_changes(hlds):
    sf = _serverfiles()
    for label, report in _two_map_changes(hlds, sf):
        assert report["init_hits"] == 1, (
            f"{label}: one rcon reached the plugin_init RH_SV_Rcon handler "
            f"{report['init_hits']} times; more than once means an earlier map's "
            f"registration was never cleared: {report!r}"
        )


def test_precache_hook_fires_once_per_rcon_after_two_map_changes(hlds):
    sf = _serverfiles()
    _require_fixed_core(_report(hlds, sf))
    for label, report in _two_map_changes(hlds, sf):
        assert report["precache_hits"] == 1, (
            f"{label}: one rcon reached the plugin_precache RH_SV_Rcon handler "
            f"{report['precache_hits']} times (0 = cleared before plugin_init, "
            f"2+ = an earlier map's registration survived): {report!r}"
        )


def test_changelevel_post_handler_does_not_fire(hlds):
    sf = _serverfiles()
    _require_reapi_369(hlds)
    start = _report(hlds, sf)

    before = witness_count(sf)
    _change_map_and_wait_init(hlds, sf, lambda: hlds.rcon(f"changelevel {MAP}"), start["seq"])
    rows = [r for r in read_witness_jsonl(sf)[before:] if r.get("event") == "hook_changelevel"]

    pre = [r for r in rows if r.get("phase") == "pre"]
    post = [r for r in rows if r.get("phase") == "post"]
    assert len(pre) == 1 and pre[0]["seq"] == start["seq"] and pre[0]["target"] == MAP, (
        f"control: expected exactly one pre handler call from the old map: {rows!r}"
    )
    assert not post, (
        f"RH_Host_Changelevel_f post handler ran after a changelevel that went through; "
        f"it runs the next map's handlers with the old map's arguments: {post!r}"
    )


def test_restart_after_set_mapname_reloads_the_real_map(hlds):
    sf = _serverfiles()
    _require_reapi_369(hlds)
    start = _report(hlds, sf)
    assert start["map"] == MAP, start

    try:
        hlds.rcon(f"amx_witness_set_mapname {FAKE_MAP}")
        named = _hook_report(hlds, sf)
        assert named["mapname_set"] == FAKE_MAP and named["mapname_true"] == MAP, (
            f"control: rh_set_mapname did not take: {named!r}"
        )

        before = witness_count(sf)
        hlds.rcon("amx_witness_restart")
        row = _wait_row(
            sf,
            lambda r: r.get("event") == "probe_init_task_fired" and r.get("seq", 0) > start["seq"],
            after_count=before, timeout=scaled(60.0),
            what="plugin_init after the restart (none means it tried to load the fake name)",
        )
        _wait_rcon(hlds)
        assert row["seq"] == start["seq"] + 1 and row["map"] == MAP, (
            f"restart did not reload {MAP}: {row!r}"
        )
        after = _hook_report(hlds, sf)
        assert after["mapname_set"] == MAP and after["mapname_true"] == MAP, (
            f"the fake name outlived the restart: {after!r}"
        )
    finally:
        _recover_real_map(hlds)


def _recover_real_map(hlds) -> None:
    """Leave the next test a server on the real map, whatever happened above."""
    try:
        _wait_rcon(hlds)
        hlds.rcon("amx_witness_reset_mapname")
        if MAP not in hlds.rcon("status"):
            # `map`, not `changelevel`: it also works when the restart left no level loaded.
            hlds.rcon(f"map {MAP}")
            _wait_rcon(hlds)
    except Exception as ex:
        warnings.warn(f"could not put the server back on {MAP} after the set_mapname case: {ex}; "
                      "later results in this run are suspect", RuntimeWarning, stacklevel=2)
