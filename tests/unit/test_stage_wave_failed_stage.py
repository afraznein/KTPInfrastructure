"""A failed stage leaves nothing for the 03:00 swap to activate.

The nightly swap moves every `*.new` it finds with no check of its own, so a
stage that failed part-way used to leave a truncated `.new` (a dropped link) or
a split fleet (20 instances staged, 4 not) to activate at 03:00, while the
operator had been told the stage failed and the ledger held nothing.

Now an upload lands under a name no swap glob matches and is renamed only once
its md5 checks; a stage that fails anywhere removes what it landed, by md5; and
when that cannot be confirmed -- or the stage was a deliberate stack -- the wave
is recorded as PARTIAL with the instances that will activate. Staging is also
refused in the window around the swap.

Runs against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

import pytest

from tests.unit.stage_harness import (MODULE, MODULES, TUESDAY_EVENING, at, harness,  # noqa: F401
                                      load, md5)

sw = load("stage_wave_failed_stage", "stage-wave.py")
d2f = sw.d2f


def _artifact(h):
    return d2f.build_artifacts([str(h.module)], override_remote=None)[0]


# -- the upload itself ------------------------------------------------------------

def test_an_upload_is_written_under_a_name_the_swap_cannot_match(harness):
    out = d2f.deploy_to_instance("denver", d2f.SERVERS["denver"], 27015, [_artifact(harness)],
                                 dry_run=False)
    assert [o.status for o in out] == ["ok"]
    (_hk, remote), = harness.fleet.puts
    assert remote.endswith(f"{MODULE}.new.partial")
    assert harness.fleet.files("denver", 27015, "**/*.partial") == []
    assert harness.staged() == [f"denver:27015:{MODULES}/{MODULE}.new"]


@pytest.mark.parametrize("fault", ["truncate", "corrupt", "raise"])
def test_a_broken_upload_leaves_no_new_and_no_partial(harness, fault):
    harness.fleet.put_faults[("denver", 27015, MODULE)] = fault
    out = d2f.deploy_to_instance("denver", d2f.SERVERS["denver"], 27015, [_artifact(harness)],
                                 dry_run=False)
    assert out[0].status in d2f.FAIL_STATUSES
    assert harness.staged() == []
    assert harness.fleet.files("denver", 27015, "**/*.partial") == []


# -- a stage that fails on some instances ------------------------------------------

def test_a_part_failed_stage_removes_what_it_landed(harness):
    harness.fleet.put_faults[("denver", 27017, MODULE)] = "raise"
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert "nothing will activate" in str(code)
    assert harness.staged() == []
    assert harness.waves() == []


def test_removal_takes_only_this_waves_md5(harness):
    """A `.new` of the same name with another md5 is someone else's, and stays."""
    foreign = harness.fleet.write("denver", 27016, f"{MODULES}/{MODULE}.new", b"someone else")
    plan = {"denver": {27016: [(MODULE, MODULES, harness.md5)]}}
    states, errs = sw.remove_staged(plan)
    assert errs == {} and states == {("denver", 27016, MODULE): "foreign"}
    assert foreign.read_bytes() == b"someone else"


def test_an_unconfirmed_removal_records_a_partial_wave(harness):
    harness.fleet.put_faults[("denver", 27015, MODULE)] = "raise"
    harness.fleet.exec_fail_if = lambda hk, cmd: hk == "dallas" and " GONE" in cmd
    code = harness.main("--hosts", "denver,dallas", *harness.stage_args())
    msg = str(code)
    assert "PARTIAL: 5 instance(s) WILL ACTIVATE" in msg
    assert "removal could not be confirmed" in msg
    (wave,) = harness.waves()
    assert wave["partial"]["will_activate"] == [f"dallas:{p}" for p in range(27015, 27020)]
    # Denver's landed files were confirmed gone; Dallas's are still there.
    assert {s.split(":")[0] for s in harness.staged()} == {"dallas"}


def test_a_stacked_stage_is_not_unpicked_and_is_recorded_partial(harness):
    harness.fleet.put_faults[("denver", 27019, MODULE)] = "raise"
    code = harness.main("--hosts", "denver", *harness.stage_args("--allow-existing-new"))
    assert "PARTIAL: 4 instance(s) WILL ACTIVATE" in str(code)
    assert "--allow-existing-new" in str(code)
    assert len(harness.staged()) == 4
    (wave,) = harness.waves()
    assert wave["partial"]["will_activate"] == [f"denver:{p}" for p in range(27015, 27019)]


def test_a_clean_stage_records_a_whole_wave(harness):
    assert harness.main("--hosts", "denver", *harness.stage_args()) == 0
    assert len(harness.staged()) == 5
    (wave,) = harness.waves()
    assert wave["partial"] is None


# -- the window around the swap ----------------------------------------------------

@pytest.mark.parametrize("hh,mm,inside", [(2, 49, False), (2, 50, True), (3, 0, True),
                                          (3, 14, True), (3, 15, False), (21, 0, False)])
def test_the_swap_window_bounds(hh, mm, inside):
    assert sw.in_swap_window(at(2026, 12, 2, hh, mm)) is inside


def test_staging_in_the_swap_window_is_refused_before_any_connection(harness):
    code = harness.main("--hosts", "denver", *harness.stage_args(), now=at(2026, 12, 2, 2, 55))
    assert "02:50-03:15 ET" in str(code)
    assert harness.fleet.exec_log == [] and harness.fleet.puts == []


def test_the_window_can_be_overridden(harness):
    code = harness.main("--hosts", "denver", *harness.stage_args("--allow-swap-window"),
                        now=at(2026, 12, 2, 2, 55))
    assert code == 0 and len(harness.staged()) == 5


def test_a_dry_run_in_the_window_is_not_refused(harness):
    code = harness.main("--hosts", "denver", "--dry-run", *harness.stage_args(),
                        now=at(2026, 12, 2, 2, 55))
    assert code == 0 and harness.fleet.puts == []


# -- outcomes that are not "ok" can still have left a .new --------------------------

def test_a_reply_lost_after_the_rename_is_still_taken_back(harness):
    """The mv ran, then the reply was lost: the outcome is a failure, the file is real."""
    harness.fleet.exec_lose_reply_if = (
        lambda hk, cmd: "dod-27017" in cmd and cmd.startswith("mv -f "))
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert "nothing will activate" in str(code)
    assert harness.staged() == []
    assert harness.waves() == []


def test_a_lost_reply_whose_removal_cannot_be_confirmed_is_recorded(harness):
    harness.fleet.exec_lose_reply_if = (
        lambda hk, cmd: "dod-27017" in cmd and cmd.startswith("mv -f "))
    harness.fleet.exec_fail_if = lambda hk, cmd: " GONE" in cmd
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert "PARTIAL: 5 instance(s) WILL ACTIVATE" in str(code)
    (wave,) = harness.waves()
    assert "denver:27017" in wave["partial"]["will_activate"]


def test_an_unreachable_host_that_never_got_a_byte_is_not_counted(harness):
    """ssh_fail wrote nothing, so an unreadable removal there is not a pending activation."""
    harness.fleet.down.add("denver")
    # The dropped-native read would refuse the down host too; this is about the push.
    harness.mp.setattr(sw, "dropped_natives", lambda hks, arts, pf=None: ([], []))
    code = harness.main("--hosts", "denver,dallas", *harness.stage_args(),
                        "--allow-existing-new")
    # --allow-existing-new skips the attribution read that would refuse the down host.
    assert "PARTIAL: 5 instance(s) WILL ACTIVATE" in str(code)
    (wave,) = harness.waves()
    assert all(i.startswith("dallas:") for i in wave["partial"]["will_activate"])


def test_a_stage_that_reached_nothing_on_a_down_host_unwinds_cleanly(harness):
    harness.fleet.put_faults[("dallas", 27015, MODULE)] = "raise"
    harness.fleet.down.add("denver")
    harness.mp.setattr(sw, "preflight_attribution",
                       lambda hks, pf=None: {hk: {"found": [], "err": None} for hk in hks})
    harness.mp.setattr(sw, "dropped_natives", lambda hks, arts, pf=None: ([], []))
    code = harness.main("--hosts", "denver,dallas", *harness.stage_args())
    assert "nothing will activate" in str(code)
    assert harness.staged() == []


def test_the_window_is_checked_again_right_before_staging(harness):
    calls = iter([False, True])
    harness.mp.setattr(sw, "in_swap_window", lambda now=None: next(calls))
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert "02:50-03:15 ET" in str(code)
    assert harness.fleet.puts == []


def _corrupt_partial_before_rename(h, port):
    """Changes the partial after its md5 check, so the md5 after the rename is wrong."""
    def before(hk, cmd):
        if hk == "denver" and cmd.startswith("mv -f '") and f"dod-{port}" in cmd:
            p = h.fleet.instance("denver", port) / MODULES / f"{MODULE}.new.partial"
            p.write_bytes(b"bytes changed under the rename")
    return before


def test_a_wrong_md5_after_the_rename_is_discarded(harness):
    harness.fleet.exec_before = _corrupt_partial_before_rename(harness, 27017)
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert "nothing will activate" in str(code)
    assert harness.staged() == []
    assert harness.waves() == []


def test_a_wrong_md5_file_that_could_not_be_discarded_is_counted(harness):
    harness.fleet.exec_before = _corrupt_partial_before_rename(harness, 27017)
    harness.fleet.exec_fail_if = (
        lambda hk, cmd: cmd.startswith("rm -f '") and cmd.endswith(f"{MODULE}.new'"))
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert "PARTIAL: 1 instance(s) WILL ACTIVATE" in str(code)
    (wave,) = harness.waves()
    assert wave["partial"]["will_activate"] == ["denver:27017"]


# -- Ctrl-C during the stage ----------------------------------------------------------

def test_ctrl_c_stops_the_stage_and_takes_back_what_landed(harness, monkeypatch):
    """The interrupt lands while the first instance is uploading; nothing may be left to swap."""
    import threading
    real_deploy, real_as_completed = d2f.deploy_to_instance, sw.as_completed
    interrupted, calls = threading.Event(), []

    def slow_deploy(hk, info, port, arts, dry_run):
        calls.append((hk, port))
        if len(calls) == 1:
            interrupted.wait(10)
        return real_deploy(hk, info, port, arts, dry_run=dry_run)

    def ctrl_c_once(fs):
        if not interrupted.is_set():
            interrupted.set()
            raise KeyboardInterrupt
        return real_as_completed(fs)

    monkeypatch.setattr(d2f, "deploy_to_instance", slow_deploy)
    monkeypatch.setattr(sw, "as_completed", ctrl_c_once)
    code = harness.main("--hosts", "denver", "--parallel", "1", *harness.stage_args())
    assert "nothing will activate" in str(code)
    assert calls == [("denver", 27015)]
    assert harness.staged() == []
    assert harness.waves() == []
