"""`ktp-verify-deploy.py --check-runtime` must not sign a wave off without a runtime check.

The morning-after sign-off is `ktp-verify-deploy.py --check-runtime`. When the
reference's rcon leg failed, or a wrong password drew "Bad rcon_password." and
parsed to no plugins, no instance was runtime-checked and the run still exited
GREEN. These cases drive the real rcon parse with a canned reply, so nothing
opens a socket or touches a host.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import types

import pytest

_SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "scripts")


def _load():
    name = "ktp_verify_deploy_runtime_verdict"
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(_SCRIPTS, "ktp-verify-deploy.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


vd = _load()
REF = "74.91.121.9:27015"
GOOD = {"addons/ktpamx/plugins/KTPMatchHandler.amxx": "a" * 64}

TABLE = """KTP plugin versions
Name                             Version        SHA        Built
-------------------------------- -------------- ---------- ----------------
KTP Match Handler                0.10.180       abc1234    2026-11-30_12:00
KTP HUD Observer                 1.2.0          def5678    2026-11-01_09:00
Total: 2 KTP plugin(s) loaded
"""
BAD_PASSWORD = "Bad rcon_password.\n"


def _fleet(monkeypatch, replies, manifests=None):
    """SSH replaced; rcon replaced at the client so the real parse runs."""
    manifests = manifests or {}

    def connect(host, *a, **k):
        return types.SimpleNamespace(host=host, close=lambda: None)

    class FakeRcon:
        def __init__(self, host, port, password, timeout):
            self.key = (host, port)

        def execute(self, cmd):
            reply = replies.get(self.key, replies["default"])
            if isinstance(reply, Exception):
                raise reply
            return reply

    monkeypatch.setattr(vd, "ssh_connect", connect)
    monkeypatch.setattr(vd, "collect_artifacts",
                        lambda ssh, port, *a: dict(manifests.get((ssh.host, port), GOOD)))
    monkeypatch.setattr(vd, "list_new_files", lambda ssh, port: [])
    monkeypatch.setattr(vd, "_RconClient", FakeRcon)
    monkeypatch.setattr(vd, "RCON_PASS", "not-a-real-password")


def test_control_a_healthy_fleet_is_green(monkeypatch):
    _fleet(monkeypatch, {"default": TABLE})
    rep = vd.verify_fleet(REF, "all", include_engine=False, check_runtime=True)
    assert "error" not in rep
    assert rep["overall"] == "green"
    assert all(d["runtime_count"] == 2 for d in rep["instances"].values())


def test_a_bad_rcon_password_at_the_reference_is_no_verdict(monkeypatch):
    _fleet(monkeypatch, {"default": TABLE, ("74.91.121.9", 27015): BAD_PASSWORD})
    rep = vd.verify_fleet(REF, "all", include_engine=False, check_runtime=True)
    assert rep["overall"] == "red"
    assert "no instance" in rep["error"]
    assert "no plugin table" in rep["reference"]["runtime_error"]


def test_a_failed_reference_rcon_is_no_verdict(monkeypatch):
    _fleet(monkeypatch, {"default": TABLE,
                         ("74.91.121.9", 27015): vd.RconError("timed out")})
    rep = vd.verify_fleet(REF, "all", include_engine=False, check_runtime=True)
    assert rep["overall"] == "red"
    assert "timed out" in rep["error"]


def test_without_check_runtime_the_rcon_leg_is_not_judged(monkeypatch):
    _fleet(monkeypatch, {"default": BAD_PASSWORD})
    rep = vd.verify_fleet(REF, "all", include_engine=False, check_runtime=False)
    assert "error" not in rep and rep["overall"] == "green"


def test_main_exits_fatal_not_green_on_a_bad_reference_password(monkeypatch, capsys):
    _fleet(monkeypatch, {"default": TABLE, ("74.91.121.9", 27015): BAD_PASSWORD})
    monkeypatch.setattr(vd, "require_current", lambda *a, **k: None)
    monkeypatch.setattr(vd, "resolve_credentials", lambda **k: [])
    monkeypatch.setattr(sys, "argv", ["ktp-verify-deploy.py", "--check-runtime"])
    assert vd.main() == vd.EXIT_FATAL
    assert "FATAL" in capsys.readouterr().err


def test_main_control_a_healthy_fleet_exits_green(monkeypatch, capsys):
    _fleet(monkeypatch, {"default": TABLE})
    monkeypatch.setattr(vd, "require_current", lambda *a, **k: None)
    monkeypatch.setattr(vd, "resolve_credentials", lambda **k: [])
    monkeypatch.setattr(sys, "argv", ["ktp-verify-deploy.py", "--check-runtime"])
    assert vd.main() == vd.EXIT_GREEN


def test_a_missing_hud_observer_is_red_on_disk(monkeypatch):
    ref = dict(GOOD, **{"addons/ktpamx/plugins/KTPHudObserver.amxx": "e" * 64})
    manifests = {(h["host"], p): ref for h in vd.GAME_HOSTS for p in h["ports"]}
    manifests[("66.163.114.109", 27019)] = dict(GOOD)
    _fleet(monkeypatch, {"default": TABLE}, manifests=manifests)
    rep = vd.verify_fleet(REF, "all", include_engine=False, check_runtime=False)
    assert rep["instances"]["DEN5"]["missing"] == ["addons/ktpamx/plugins/KTPHudObserver.amxx"]
    assert rep["overall"] == "red"


def test_a_hud_observer_that_did_not_load_is_red_at_runtime(monkeypatch):
    without = "\n".join(l for l in TABLE.splitlines() if "HUD Observer" not in l)
    _fleet(monkeypatch, {"default": TABLE, ("74.91.123.64", 27017): without})
    rep = vd.verify_fleet(REF, "all", include_engine=False, check_runtime=True)
    assert rep["instances"]["NYC3"]["runtime_missing"] == ["KTP HUD Observer"]
    assert rep["overall"] == "red"
