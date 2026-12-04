"""Run stage-wave.py's main() against a FakeFleet, with the clock and the ledger pinned."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
import types
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.unit.fake_fleet import FakeFleet

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(_ROOT, "scripts")
ET = ZoneInfo("America/New_York")
MODULES = "serverfiles/dod/addons/ktpamx/modules"
MODULE = "dodx_ktp_i386.so"
PLUGINS = "serverfiles/dod/addons/ktpamx/plugins"
PLUGIN = "ktp_harness.amxx"
PLUGIN_NATIVES = ["register_plugin", "get_user_name"]


def at(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ET).timestamp()


# A Tuesday evening: the swap is Wednesday, well clear of the Sunday and swap-window gates.
TUESDAY_EVENING = at(2026, 12, 1, 21)


def load(mod_name, filename):
    if "paramiko" not in sys.modules:
        stub = types.ModuleType("paramiko")
        stub.SSHClient = object
        stub.AutoAddPolicy = object
        sys.modules["paramiko"] = stub
    spec = importlib.util.spec_from_file_location(mod_name, os.path.join(SCRIPTS, filename))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


class Harness:
    def __init__(self, sw, tmp_path, monkeypatch):
        self.sw = sw
        self.mp = monkeypatch
        self.fleet = FakeFleet(tmp_path / "fleet", sw.d2f.SERVERS)
        self.fleet.install(monkeypatch, sw, sw.d2f)
        self.ledger_dir = tmp_path / "waves"
        monkeypatch.setenv("KTP_WAVE_LEDGER_DIR", str(self.ledger_dir))
        for k in ("KTP_DEPLOY_ACTOR", "SUDO_USER"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setattr(sw.freshness, "require_current", lambda *a, **k: None)
        self.module = tmp_path / "local" / MODULE
        self.module.parent.mkdir(parents=True)
        self.module.write_bytes(b"\x7fELF-new-dodx" * 128)
        self.md5 = md5(self.module.read_bytes())
        # Every instance runs an older build, so the fleet read has a live file to see.
        self.live = b"\x7fELF-live-dodx"
        # And a plugin, so the dropped-native gate has something loading to read.
        self.plugin = sw.natgate._synth_amxx(PLUGIN_NATIVES)
        for hk, info in sw.d2f.SERVERS.items():
            for p in info["ports"]:
                self.fleet.write(hk, p, f"{MODULES}/{MODULE}", self.live)
                self.fleet.write(hk, p, f"{PLUGINS}/{PLUGIN}", self.plugin)

    def main(self, *argv, now=TUESDAY_EVENING):
        self.mp.setattr(self.sw.time, "time", lambda: now)
        self.mp.setattr(sys, "argv", ["stage-wave.py", *argv])
        code = 0
        try:
            self.sw.main()
        except SystemExit as e:
            code = e.code
        return code

    def stage_args(self, *extra):
        return ["-f", str(self.module), "--expect", f"{MODULE}={self.md5}",
                "--allow-missing-base", "--allow-unreconciled", *extra]

    def staged(self):
        return self.fleet.all_files(".new")

    def waves(self):
        import json
        if not self.ledger_dir.is_dir():
            return []
        return [json.loads(p.read_text(encoding="utf-8"))
                for p in sorted(self.ledger_dir.glob("wave-*.json"))]


@pytest.fixture
def harness(request, tmp_path, monkeypatch):
    sw = request.module.sw
    return Harness(sw, tmp_path, monkeypatch)
