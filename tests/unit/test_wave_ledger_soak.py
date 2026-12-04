"""Soak waves, the reconcile row check, cancelled waves and corrupt entries.

A `--ports` soak recorded no target list, so `reconcile` compared its md5
against every instance of its hosts and read "NOT activated -- 1/5" for ever,
`cancel` refused it, and the next stage was blocked behind a row that could not
honestly flip while the rest of the fleet ran the old build. The ruling: a soak
records its targets, is judged on them, and once they verify it is closed as
SOAK VERIFIED with no row flip.

Nothing here touches the fleet, the network, or the real ledger directory.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import sys
import types

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load():
    spec = importlib.util.spec_from_file_location(
        "ktp_wave_ledger_soak", os.path.join(_ROOT, "scripts", "ktp-wave-ledger.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ktp_wave_ledger_soak"] = mod
    spec.loader.exec_module(mod)
    return mod


wl = _load()

OLD = "35353535353535353535353535353535"
NEW = "91919191919191919191919191919191"
BASE = "ktp_cvar.amxx"
PLUGINS = "serverfiles/dod/addons/ktpamx/plugins"
DEN = [f"denver:{p}" for p in range(27015, 27020)]
SOAK_TARGET = "denver:27018"

ROW_OLD = f"""\
| Component | Live | Since | Verified hash |
|---|---|---|---|
| KTPCvarChecker | **7.37** | 09-08 | **`{OLD}`** |
"""
# The incoming md5 written into the row tail at stage time: present, not flipped.
ROW_TAIL_ONLY = f"""\
| Component | Live | Since | Verified hash |
|---|---|---|---|
| KTPCvarChecker | **7.37** | 09-08 | **`{OLD}`** -- staged `{NEW}`, not yet live |
"""
ROW_FLIPPED = f"""\
| Component | Live | Since | Verified hash |
|---|---|---|---|
| KTPCvarChecker | **7.38** | 09-09 | **`{NEW}`** -- rollback `{OLD}` |
"""


@pytest.fixture(autouse=True)
def _isolated_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("KTP_WAVE_LEDGER_DIR", str(tmp_path / "waves"))
    (tmp_path / "expected-binaries.conf").write_text("", encoding="utf-8")
    monkeypatch.setenv("KTP_EXPECTED_BINARIES", str(tmp_path / "expected-binaries.conf"))


def _md(tmp_path, text):
    p = tmp_path / "rows.md"
    p.write_text(text, encoding="utf-8")
    return str(p)


def _soak(days_ago=2.0, instances=(SOAK_TARGET,)):
    staged = dt.datetime.now(dt.timezone.utc).timestamp() - days_ago * 86400
    return wl.record_wave([{"basename": BASE, "md5": NEW, "remote_dir": PLUGINS}],
                          hosts=["denver"], targets=len(instances), narrowed=True,
                          instances=list(instances), staged_at=staged)


def _fleet_wave(days_ago=2.0):
    staged = dt.datetime.now(dt.timezone.utc).timestamp() - days_ago * 86400
    return wl.record_wave([{"basename": BASE, "md5": NEW, "remote_dir": PLUGINS}],
                          hosts=["denver"], targets=5, staged_at=staged)


def _read(live, staged=None):
    r = types.SimpleNamespace(live={BASE: dict(live)}, staged={}, errors={})
    if staged:
        r.staged[BASE] = dict(staged)
    return r


def _serve(read, monkeypatch):
    monkeypatch.setattr(wl, "fleet_read", lambda basenames, hosts=None: read)


def _run(argv):
    try:
        return wl.main(argv)
    except SystemExit as ex:
        return ex.code


SOAKED = {i: (NEW if i == SOAK_TARGET else OLD) for i in DEN}


# -- the soak wave -----------------------------------------------------------

def test_a_soak_records_its_targets():
    _soak()
    (_p, e), = wl.load_waves()
    assert e["instances"] == [SOAK_TARGET] and e["narrowed"] is True


def test_a_malformed_instance_is_refused():
    with pytest.raises(ValueError):
        wl.record_wave([{"basename": BASE, "md5": NEW}], hosts=["denver"], targets=1,
                       narrowed=True, instances=["denver"])


def test_an_activated_soak_is_soak_verified_without_a_row_flip(tmp_path, monkeypatch, capsys):
    _soak()
    _serve(_read(SOAKED), monkeypatch)
    rc = _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "SOAK VERIFIED" in out and "SOAK: ktp_cvar.amxx" in out
    assert "NOT_UNIFORM" not in out and "LIVE_NOT_ON_ROW" not in out
    assert wl.load_waves() == []
    (_p, e), = wl.load_waves(include_reconciled=True)
    assert e["soak_verified_by"] == "reconcile" and not e.get("reconciled_at")


def test_the_gate_clears_once_the_soak_is_verified(tmp_path, monkeypatch, capsys):
    md = _md(tmp_path, ROW_OLD)
    _soak()
    assert wl.gate(md, auto_clear=False).status == "blocked"
    _serve(_read(SOAKED), monkeypatch)
    assert _run(["--claude-md", md, "reconcile"]) == 0
    capsys.readouterr()
    assert wl.gate(md, auto_clear=False).status == "clear"


def test_a_soak_that_did_not_activate_stays_open(tmp_path, monkeypatch, capsys):
    _soak()
    _serve(_read({i: OLD for i in DEN}), monkeypatch)
    _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile"])
    assert "NOT activated -- 0/1" in capsys.readouterr().out
    assert len(wl.load_waves()) == 1


def test_a_soak_md5_off_its_targets_is_still_drift():
    _soak()
    spread = dict(SOAKED, **{"denver:27015": NEW})
    found = wl.sweep(_read(spread), ROW_OLD, wl.load_waves(include_reconciled=True))
    kinds = {f.kind for f in found}
    assert "NOT_UNIFORM" in kinds and "LIVE_NOT_ON_ROW" in kinds
    assert "SOAK" not in kinds


def test_control_a_fleet_wave_on_one_instance_is_still_a_partial_activation(
        tmp_path, monkeypatch, capsys):
    _fleet_wave()
    _serve(_read(SOAKED), monkeypatch)
    assert _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile"]) == 1
    out = capsys.readouterr().out
    assert "NOT activated -- 1/5" in out and "NOT_UNIFORM" in out
    assert len(wl.load_waves()) == 1


def test_no_fleet_never_verifies_a_soak(tmp_path, capsys):
    _soak()
    _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile", "--no-fleet"])
    assert "left open" in capsys.readouterr().out
    assert len(wl.load_waves()) == 1


def test_cancel_check_reads_only_the_soak_targets():
    _soak(days_ago=0.1)
    (_p, e), = wl.load_waves()
    assert wl.cancel_check(e, _read({i: OLD for i in DEN})).ok
    assert not wl.cancel_check(e, _read(SOAKED)).ok


def test_a_live_md5_off_the_soak_targets_does_not_refuse_its_cancel():
    """Another instance running the md5 is not this soak having activated."""
    _soak(days_ago=0.1)
    (_p, e), = wl.load_waves()
    assert wl.cancel_check(e, _read(dict({i: OLD for i in DEN}, **{"denver:27015": NEW}))).ok


# -- reconcile --no-fleet uses the gate's row check ------------------------

def test_no_fleet_does_not_reconcile_a_row_that_only_carries_the_md5_in_its_tail(tmp_path, capsys):
    _fleet_wave()
    assert _run(["--claude-md", _md(tmp_path, ROW_TAIL_ONLY), "reconcile", "--no-fleet"]) == 1
    assert "presence is not a flip" in capsys.readouterr().out
    assert len(wl.load_waves()) == 1


def test_control_no_fleet_reconciles_a_flipped_row(tmp_path, capsys):
    _fleet_wave()
    assert _run(["--claude-md", _md(tmp_path, ROW_FLIPPED), "reconcile", "--no-fleet"]) == 0
    assert wl.load_waves() == []


# -- cancelled waves in the sweep ------------------------------------------

def _cancelled():
    _fleet_wave(days_ago=0.1)
    (p, e), = wl.load_waves()
    wl.mark_cancelled(p, e, "unstaged", "test")


def test_a_new_restaged_from_a_cancelled_wave_is_unledgered():
    _cancelled()
    read = _read({i: OLD for i in DEN}, staged={"denver:27016": NEW})
    found = wl.sweep(read, ROW_OLD, wl.load_waves(include_reconciled=True))
    assert [f.kind for f in found] == ["STAGED_UNLEDGERED"]


def test_a_live_md5_from_a_cancelled_wave_is_unledgered_live():
    _cancelled()
    found = wl.sweep(_read({i: NEW for i in DEN}), ROW_OLD, wl.load_waves(include_reconciled=True))
    assert "UNLEDGERED_LIVE" in {f.kind for f in found}
    assert "LIVE_NOT_ON_ROW" not in {f.kind for f in found}


def test_control_a_pending_wave_still_accounts_for_its_new():
    _fleet_wave(days_ago=0.1)
    read = _read({i: OLD for i in DEN}, staged={"denver:27016": NEW})
    assert wl.sweep(read, ROW_OLD, wl.load_waves(include_reconciled=True)) == []


# -- a corrupt ledger entry ---------------------------------------------------

def _corrupt(name="wave-20990101T000000Z.json", body="{ truncated"):
    d = wl.ledger_dir()
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
        fh.write(body)


def test_a_corrupt_entry_makes_the_gate_inconclusive(tmp_path):
    _corrupt()
    res = wl.gate(_md(tmp_path, ROW_OLD), auto_clear=False)
    assert res.status == "inconclusive"
    assert any("could not be parsed" in ln for ln in res.lines)


def test_an_entry_that_parses_but_is_not_a_wave_is_corrupt(tmp_path):
    _corrupt(body=json.dumps({"wave_id": "x"}))
    assert wl.gate(_md(tmp_path, ROW_OLD), auto_clear=False).status == "inconclusive"


def test_control_an_empty_ledger_gate_is_clear(tmp_path):
    os.makedirs(wl.ledger_dir())
    assert wl.gate(_md(tmp_path, ROW_OLD), auto_clear=False).status == "clear"


def test_a_corrupt_entry_fails_reconcile_and_sweep_as_could_not_check(tmp_path, monkeypatch, capsys):
    _corrupt()
    md = _md(tmp_path, ROW_OLD)
    _serve(_read({i: OLD for i in DEN}), monkeypatch)
    assert _run(["--claude-md", md, "reconcile"]) == 2
    assert _run(["--claude-md", md, "sweep"]) == 2
    assert "could not be parsed" in capsys.readouterr().err


def test_record_cli_records_a_soak(capsys):
    rc = _run(["record", "-a", f"{BASE}={NEW}:{PLUGINS}", "--hosts", "denver",
               "--targets", "1", "--instances", SOAK_TARGET])
    assert rc == 0
    (_p, e), = wl.load_waves()
    assert wl.is_soak(e)


# -- a due wave that activated nowhere ---------------------------------------

def test_a_due_fleet_wave_that_activated_nowhere_fails(tmp_path, monkeypatch, capsys):
    """A uniformly old fleet matches its row, so only the wave itself can say the swap missed."""
    _fleet_wave()
    _serve(_read({i: OLD for i in DEN}, staged={i: NEW for i in DEN}), monkeypatch)
    rc = _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile"])
    cap = capsys.readouterr()
    assert rc == 1, cap.out
    assert "NOT activated -- 0/5" in cap.out
    assert "did not activate on every target" in cap.err
    assert len(wl.load_waves()) == 1


def test_a_due_soak_that_did_not_activate_fails(tmp_path, monkeypatch, capsys):
    _soak()
    _serve(_read({i: OLD for i in DEN}), monkeypatch)
    assert _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile"]) == 1
    assert "did not activate on every target" in capsys.readouterr().err


def test_control_a_wave_not_yet_due_is_not_judged(tmp_path, monkeypatch, capsys):
    _fleet_wave(days_ago=-1.0)
    _serve(_read({i: OLD for i in DEN}, staged={i: NEW for i in DEN}), monkeypatch)
    assert _run(["--claude-md", _md(tmp_path, ROW_OLD), "reconcile"]) == 0
    assert "did not activate" not in capsys.readouterr().err
