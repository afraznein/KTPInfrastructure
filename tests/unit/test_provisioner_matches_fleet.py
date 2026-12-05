"""Provisioning and clone scripts must not undo what the fleet runs."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
CLONE = ROOT / "provision" / "clone-ktp-stack.sh.example"
DOD_BASE = ROOT / "scripts" / "package-dod-base.sh"
PROVISION = ROOT / "provision" / "provision-gameserver.sh"
ENTRYPOINT = ROOT / "runtime" / "entrypoint.sh"


def _stub(bindir: Path, name: str, body: str) -> None:
    p = bindir / name
    p.write_text("#!/bin/sh\n" + body + "\n", newline="\n")
    p.chmod(0o755)


@pytest.mark.parametrize("running", [True, False])
def test_clone_refuses_a_live_host_before_the_first_extract(tmp_path, running):
    """Runs the clone script with `pgrep` and `tar` stubbed; nothing is extracted on a live host."""
    import os
    import shutil
    import subprocess
    if shutil.which("bash") is None or os.name == "nt" or os.geteuid() == 0:
        pytest.skip("needs a POSIX bash and a non-root user")
    home, art, bindir = tmp_path / "home", tmp_path / "art", tmp_path / "bin"
    (home / "dod-27015" / "serverfiles").mkdir(parents=True)
    for rel in ("engine/hlds_linux", "engine/engine_i486.so", "ktpamx/dlls/ktpamx_i386.so",
                "ktpamx/modules/dodx_ktp_i386.so", "ktpamx/modules/reapi_ktp_i386.so",
                "ktpamx/modules/amxxcurl_ktp_i386.so"):
        (art / rel).parent.mkdir(parents=True, exist_ok=True)
        (art / rel).write_bytes(b"x")
    base = tmp_path / "dod-base.tar.gz"
    base.write_bytes(b"x")
    bindir.mkdir()
    calls = tmp_path / "tar.calls"
    _stub(bindir, "pgrep", "exit 0" if running else "exit 1")
    _stub(bindir, "tar", f'echo "$*" >> "{calls}"; exit 1')
    _stub(bindir, "timedatectl", "echo America/New_York")
    r = subprocess.run(["bash", str(CLONE), str(art), "--dod-base", str(base),
                        "--instances", "1"],
                       capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HOME=str(home), PATH=f"{bindir}:{os.environ['PATH']}"))
    extracts = [ln for ln in (calls.read_text().splitlines() if calls.exists() else [])
                if "-x" in ln.split()[0]]
    if running:
        assert r.returncode != 0 and "RUNNING" in r.stdout + r.stderr, r.stdout + r.stderr
        assert extracts == []
    else:
        # Control: with no server up the script gets as far as the extract.
        assert extracts, r.stdout + r.stderr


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


@pytest.mark.parametrize("whole_tree", [False, True])
def test_a_lone_provisioner_stops_in_preflight(tmp_path, whole_tree):
    """Run the way an old doc said (one downloaded file), it used to stop half-way at the chrt step."""
    import os
    import shutil
    import subprocess
    if shutil.which("bash") is None or os.name == "nt":
        pytest.skip("needs a POSIX bash")
    text = PROVISION.read_text(encoding="utf-8")
    start = text.index("# Later steps install files from the rest of the repo.")
    block = text[start:text.index("\ndone\n", start) + len("\ndone\n")]
    (tmp_path / "provision").mkdir()
    runner = tmp_path / "provision" / "preflight.sh"
    runner.write_text('log_error() { echo "$1" >&2; }\n' + block + "echo PREFLIGHT_OK\n",
                      newline="\n")
    if whole_tree:
        for rel in ("scripts/ktp-apply-chrt.sh.in",
                    "monitoring/fleet-health/ktp-fleet-health.sh"):
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text("x")
    r = subprocess.run(["bash", str(runner)], capture_output=True, text=True, timeout=30)
    if whole_tree:
        assert r.returncode == 0 and "PREFLIGHT_OK" in r.stdout, r.stderr
    else:
        assert r.returncode == 1 and "PREFLIGHT_OK" not in r.stdout
        assert "KTPInfrastructure clone" in r.stderr
    # Preflight sits before the first change the provisioner makes to the host.
    assert start < text.index("apt-get")
