"""`stage-wave.py --unstage WAVE_ID` takes a staged wave back before its swap.

`ktp-wave-ledger.py cancel` only records an unstage somebody already did by hand
over SSH. This removes exactly that wave's `.new` files, matched by md5, checks
the fleet holds none of them, and only then records the cancel -- reusing the
removal a failed stage uses, and the ledger's own proof that the wave did not
activate.

Runs against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

import os

from tests.unit.stage_harness import MODULE, MODULES, harness, load  # noqa: F401

sw = load("stage_wave_unstage", "stage-wave.py")


def _stage(h, hosts="denver"):
    assert h.main("--hosts", hosts, *h.stage_args()) == 0
    (wave,) = h.waves()
    return wave["wave_id"]


def test_unstage_removes_the_wave_and_records_the_cancel(harness):
    wave_id = _stage(harness)
    assert len(harness.staged()) == 5
    assert harness.main("--unstage", wave_id, "--reason", "pulled in review") == 0
    assert harness.staged() == []
    (wave,) = harness.waves()
    assert wave["cancelled_reason"] == "pulled in review"
    assert wave["cancelled_by"] == "stage-wave --unstage"


def test_unstage_leaves_a_foreign_new_of_the_same_name(harness):
    wave_id = _stage(harness)
    other = harness.fleet.instance("denver", 27016) / MODULES / f"{MODULE}.new"
    other.write_bytes(b"another wave's build")
    # Cancelled, because this wave's files are gone -- but exit 1: the other file swaps tonight.
    assert harness.main("--unstage", wave_id, "--reason", "r") == 1
    assert harness.staged() == [f"denver:27016:{MODULES}/{MODULE}.new"]
    assert other.read_bytes() == b"another wave's build"
    (wave,) = harness.waves()
    assert wave["cancelled_at"]


def test_unstage_refuses_a_wave_that_already_swapped(harness):
    wave_id = _stage(harness)
    for p in range(27015, 27020):
        d = harness.fleet.instance("denver", p) / MODULES
        os.replace(d / f"{MODULE}.new", d / MODULE)
    assert harness.main("--unstage", wave_id, "--reason", "r") == 1
    (wave,) = harness.waves()
    assert not wave.get("cancelled_at")


def test_an_unreachable_host_is_could_not_look_and_records_nothing(harness):
    wave_id = _stage(harness)
    harness.fleet.down.add("denver")
    assert harness.main("--unstage", wave_id, "--reason", "r") == 2
    (wave,) = harness.waves()
    assert not wave.get("cancelled_at")
    assert len(harness.staged()) == 5


def test_a_file_that_will_not_go_is_a_finding(harness):
    wave_id = _stage(harness)
    harness.fleet.exec_fail_if = None
    real_run = harness.fleet.run

    def no_rm(hk, cmd):
        return real_run(hk, cmd.replace('rm -f "$f"', "true"))
    harness.fleet.run = no_rm
    assert harness.main("--unstage", wave_id, "--reason", "r") == 1
    (wave,) = harness.waves()
    assert not wave.get("cancelled_at")


def test_an_unknown_wave_is_could_not_look(harness):
    assert harness.main("--unstage", "20991231T000000Z", "--reason", "r") == 2


def test_unstage_needs_a_reason(harness):
    wave_id = _stage(harness)
    assert "--reason" in str(harness.main("--unstage", wave_id))
    assert len(harness.staged()) == 5


def test_unstaging_an_already_cancelled_wave_is_a_no_op(harness):
    wave_id = _stage(harness)
    assert harness.main("--unstage", wave_id, "--reason", "r") == 0
    assert harness.main("--unstage", wave_id, "--reason", "again") == 0
    (wave,) = harness.waves()
    assert wave["cancelled_reason"] == "r"


def test_a_host_the_fleet_list_does_not_know_is_could_not_look(harness):
    import json
    wave_id = _stage(harness)
    path = next(harness.ledger_dir.glob("wave-*.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["hosts"].append("oldvps")
    path.write_text(json.dumps(entry), encoding="utf-8")
    assert harness.main("--unstage", wave_id, "--reason", "r") == 2
    assert len(harness.staged()) == 5
    (wave,) = harness.waves()
    assert not wave.get("cancelled_at")


def test_unstaging_a_reconciled_wave_is_a_finding(harness):
    import json
    wave_id = _stage(harness)
    path = next(harness.ledger_dir.glob("wave-*.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["reconciled_at"], entry["reconciled_by"] = 1, "reconcile"
    path.write_text(json.dumps(entry), encoding="utf-8")
    assert harness.main("--unstage", wave_id, "--reason", "r") == 1
    assert len(harness.staged()) == 5


def _soak(h):
    assert h.main("--hosts", "denver", "--ports", "27018", *h.stage_args()) == 0
    (wave,) = h.waves()
    return wave["wave_id"]


def test_unstaging_a_soak_touches_only_its_targets(harness):
    """The same md5 staged elsewhere on the host is another wave's, so it stays."""
    wave_id = _soak(harness)
    other = harness.fleet.instance("denver", 27016) / MODULES / f"{MODULE}.new"
    other.write_bytes(harness.module.read_bytes())
    assert harness.main("--unstage", wave_id, "--reason", "r") == 0
    assert harness.staged() == [f"denver:27016:{MODULES}/{MODULE}.new"]


def test_unstaging_a_soak_verified_wave_is_refused_and_removes_nothing(harness):
    import json
    wave_id = _soak(harness)
    path = next(harness.ledger_dir.glob("wave-*.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["soak_verified_at"], entry["soak_verified_by"] = 1, "reconcile"
    path.write_text(json.dumps(entry), encoding="utf-8")
    assert harness.main("--unstage", wave_id, "--reason", "r") == 1
    assert harness.staged() == [f"denver:27018:{MODULES}/{MODULE}.new"]


def test_a_wave_already_live_is_refused_before_anything_is_removed(harness):
    """Its md5 staged again by a later wave must survive the refusal."""
    wave_id = _stage(harness)
    for p in range(27015, 27020):
        d = harness.fleet.instance("denver", p) / MODULES
        os.replace(d / f"{MODULE}.new", d / MODULE)
    again = harness.fleet.instance("denver", 27017) / MODULES / f"{MODULE}.new"
    again.write_bytes(harness.module.read_bytes())
    assert harness.main("--unstage", wave_id, "--reason", "r") == 1
    assert harness.staged() == [f"denver:27017:{MODULES}/{MODULE}.new"]
