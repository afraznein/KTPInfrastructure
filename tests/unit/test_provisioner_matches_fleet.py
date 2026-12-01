"""Provisioning and clone scripts must not undo what the fleet runs."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
CLONE = ROOT / "provision" / "clone-ktp-stack.sh.example"
DOD_BASE = ROOT / "scripts" / "package-dod-base.sh"
PROVISION = ROOT / "provision" / "provision-gameserver.sh"
ENTRYPOINT = ROOT / "runtime" / "entrypoint.sh"


def test_clone_refuses_a_live_host_before_the_first_extract():
    text = CLONE.read_text(encoding="utf-8")
    guard = text.index("pgrep -f hlds_linux")
    first_write = text.index('tar -xzf "$DOD_BASE_TAR"')
    assert guard < first_write
    assert text.count("pgrep -f hlds_linux") == 1


def test_dod_base_bundle_leaves_per_instance_configs_out():
    excludes = re.findall(r"--exclude='([^']+)'", DOD_BASE.read_text(encoding="utf-8"))
    assert "configs/hud_observer.cfg" in excludes
    assert "configs/ab_local.cfg" in excludes


def test_provisioner_neither_installs_netdata_nor_opens_its_port():
    code = [ln for ln in PROVISION.read_text(encoding="utf-8").splitlines()
            if not ln.lstrip().startswith("#")]
    body = "\n".join(code)
    assert "19999" not in body
    assert "netdata-kickstart" not in body
    assert "systemctl enable netdata" not in body
    assert "--no-netdata)" in body  # still accepted, so old invocations keep working


def test_entrypoint_sets_no_password_default_it_never_applies():
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert "changeme" not in text
    assert not re.search(r"^\s*(RCON|HLTV)_PASSWORD=", text, re.M)
