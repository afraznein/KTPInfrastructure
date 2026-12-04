"""The hand-record line stage-wave prints when its own ledger write fails.

A narrowed stage printed without its target list, so recording it by hand made a
host-wide wave that reconcile then judged across every instance of the host.
The line is run here through the ledger's own `record`, not read.
"""

from __future__ import annotations

import json
import shlex

from tests.unit.stage_harness import load

sw = load("stage_wave_hand_record", "stage-wave.py")
ledger = sw.ledger


class _Art:
    basename, md5, remote_dir = "ktp_x.amxx", "ab" * 16, "serverfiles/dod/addons/ktpamx/plugins"


def _record(tmp_path, monkeypatch, cmd):
    monkeypatch.setenv("KTP_WAVE_LEDGER_DIR", str(tmp_path / "waves"))
    argv = shlex.split(cmd)[1:]
    assert ledger.main(argv) == 0
    (path,) = (tmp_path / "waves").glob("wave-*.json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_narrowed_stage_is_recorded_with_its_targets(tmp_path, monkeypatch):
    cmd = sw.hand_record_command([_Art()], {}, ["denver"], [("denver", 27018)], narrowed=True)
    entry = _record(tmp_path, monkeypatch, cmd)
    assert entry["instances"] == ["denver:27018"] and entry["narrowed"] is True
    assert ledger.is_soak(entry)


def test_control_a_host_wide_stage_names_no_instances(tmp_path, monkeypatch):
    targets = [("denver", p) for p in range(27015, 27020)]
    cmd = sw.hand_record_command([_Art()], {}, ["denver"], targets, narrowed=False)
    assert "--instances" not in cmd
    entry = _record(tmp_path, monkeypatch, cmd)
    assert not ledger.is_soak(entry)
