"""`deploy-restart-script.py` refuses a live run in the window around the 03:00 restart.

The rule was prose in its docstring; stage-wave.py already enforced the same window in code.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-restart-script.py"
ET = ZoneInfo("America/New_York")


def _load():
    # A stub left in sys.modules would shadow paramiko for every later test module.
    had = "paramiko" in sys.modules
    if not had:
        try:
            import paramiko  # noqa: F401
            had = True
        except ImportError:
            sys.modules["paramiko"] = types.ModuleType("paramiko")
    try:
        spec = importlib.util.spec_from_file_location("_deploy_restart_window", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if not had:
            sys.modules.pop("paramiko", None)
    return mod


drs = _load()


def _at(hh, mm):
    return datetime(2026, 12, 2, hh, mm, tzinfo=ET).timestamp()


@pytest.mark.parametrize("hh,mm,inside", [
    (2, 49, False), (2, 50, True), (3, 0, True), (3, 14, True), (3, 15, False), (15, 0, False),
])
def test_the_window_bounds(hh, mm, inside):
    assert drs.in_swap_window(_at(hh, mm)) is inside


def test_a_live_run_in_the_window_is_refused(monkeypatch):
    monkeypatch.setattr(drs.time, "time", lambda: _at(3, 0))
    with pytest.raises(SystemExit, match="02:50-03:15"):
        drs.refuse_in_swap_window(False)
    drs.refuse_in_swap_window(True)


def test_control_outside_the_window_passes(monkeypatch):
    monkeypatch.setattr(drs.time, "time", lambda: _at(21, 0))
    drs.refuse_in_swap_window(False)


def test_run_fleet_script_can_run_it():
    spec = importlib.util.spec_from_file_location(
        "_rfs_window", SCRIPT.parent / "run-fleet-script.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "deploy-restart-script.py" in mod.RUNNABLE
