"""The LAN bundle packagers and the frp tunnel must not leak what they carry.

The HLTV bundle shipped the base hltv.cfg (admin password) and config backups in a
world-readable /tmp tarball; the HLStatsX bundle shipped hlstats.conf backups; the
tunnel installed whatever frp release was newest and echoed its token.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HLTV = ROOT / "scripts" / "package-hltv-bundle.sh"
HLSTATSX = ROOT / "scripts" / "package-hlstatsx-bundle.sh"
TUNNEL = ROOT / "provision" / "lan-hltv-tunnel.sh"

needs_tar = pytest.mark.skipif(shutil.which("tar") is None or os.name == "nt",
                               reason="needs GNU tar")


def _excludes(script: Path) -> list[str]:
    return re.findall(r"--exclude='([^']+)'", script.read_text())


def _tar_members(tmp: Path, src: Path, excludes: list[str], *paths: str) -> set[str]:
    out = tmp / "b.tar.gz"
    subprocess.run(["tar", "-C", str(src), *[f"--exclude={e}" for e in excludes],
                    "-czf", str(out), *paths], check=True)
    listing = subprocess.run(["tar", "-tzf", str(out)], check=True, capture_output=True,
                             text=True).stdout.split()
    return {m.lstrip("./").rstrip("/") for m in listing}


@pytest.mark.parametrize("script", [HLTV, HLSTATSX])
def test_bundles_default_outside_tmp_under_a_tight_umask(script):
    text = script.read_text()
    default = re.search(r"^DEFAULT_OUT=(\S+)", text, re.M).group(1)
    assert not default.startswith("/tmp")
    assert text.index("umask 077") < text.index("tar -C")


@needs_tar
def test_hltv_bundle_drops_base_config_and_backups(tmp_path):
    src = tmp_path / "hlds"
    for rel in ("hlds_linux", "hltv.cfg", "hltv.cfg.bak-20260101",
                "configs/hltv-27020.cfg", "configs/x.cfg.bak", "dod/liblist.gam"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("x")
    got = _tar_members(tmp_path, src, _excludes(HLTV), ".")
    assert "hlds_linux" in got and "dod/liblist.gam" in got
    for leaked in ("hltv.cfg", "hltv.cfg.bak-20260101", "configs/hltv-27020.cfg",
                   "configs/x.cfg.bak"):
        assert leaked not in got


@needs_tar
def test_hlstatsx_bundle_drops_config_backups(tmp_path):
    src = tmp_path / "hlstatsx"
    for rel in ("scripts/hlstats.pl", "scripts/hlstats.conf", "scripts/hlstats.conf.bak-1",
                "scripts/hlstats.conf.orig.bak", "sql/install.sql"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("x")
    got = _tar_members(tmp_path, src, _excludes(HLSTATSX), "scripts", "sql")
    assert "scripts/hlstats.pl" in got and "sql/install.sql" in got
    assert not any("hlstats.conf" in m for m in got)


def test_tunnel_pins_frp_and_never_prints_its_token():
    text = TUNNEL.read_text()
    assert "releases/latest" not in text
    assert re.search(r'FRP_SHA256="\$\{FRP_SHA256:-[0-9a-f]{64}\}"', text)
    assert "sha256sum -c" in text
    for line in text.splitlines():
        if line.lstrip().startswith("echo"):
            assert "$TOKEN" not in line
            assert "$TUNNEL_TOKEN" not in line or "auth.token =" in line
    assert text.count("umask 077") >= 2
