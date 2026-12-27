"""The nightly restart pins each game server to the core the ktp-chrt timer will.

If the two disagree, the timer re-pins every five minutes what the restart set,
so a live game process migrates between cores each cycle. The fleet's 4c/8t
baremetals and Chicago keep the restart's fixed maps; a box provisioned with its
own layout (the LAN box) has its map read from the timer's rendered script.

The pin block is extracted from `scripts/ktp-scheduled-restart.sh.example` by
anchor and run with `nproc` stubbed and the timer script pointed at a temp file.
The timer scripts are rendered by the real generators, so a format change in
either one fails here rather than on a host.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
RESTART = ROOT / "scripts" / "ktp-scheduled-restart.sh.example"
TEMPLATE = ROOT / "scripts" / "ktp-apply-chrt.sh.in"
DEPLOY = ROOT / "scripts" / "deploy-chrt-service.sh"
PROVISION = ROOT / "provision" / "provision-gameserver.sh"
INSTALLED = "/usr/local/bin/ktp-apply-chrt.sh"

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")

FLEET_MAP = {27015: 2, 27016: 5, 27017: 4, 27018: 3, 27019: 7}
CHICAGO_MAP = {27015: 1, 27016: 2, 27017: 3, 27018: 0}


def _between(text: str, start: str, end: str) -> str:
    assert text.count(start) == 1, start
    i = text.index(start)
    return text[i:text.index(end, i)]


def _bash(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, "-c", script, "_", *args], capture_output=True,
                          text=True, encoding="utf-8", timeout=30)


def _render_timer(out: Path, snippet: str, prelude: str = "", args=()) -> Path:
    script = "\n".join(["set -e", "log_info() { :; }", 'log_error() { echo "$1" >&2; }',
                        f'CHRT_TEMPLATE="{TEMPLATE.as_posix()}"', prelude,
                        snippet.replace(INSTALLED, out.as_posix())])
    r = _bash(script, *args)
    assert r.returncode == 0, r.stderr
    return out


def _deploy_timer(out: Path, *args: str) -> Path:
    text = DEPLOY.read_text(encoding="utf-8")
    snippet = _between(text, "CHICAGO=false", f"chmod +x {INSTALLED}")
    snippet = snippet.replace('CHRT_TEMPLATE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/'
                              'ktp-apply-chrt.sh.in"', "")
    return _render_timer(out, snippet, args=args)


def _provision_timer(out: Path, cpus: int, servers: int) -> Path:
    text = PROVISION.read_text(encoding="utf-8")
    snippet = _between(text, "# Build the port->CPU pinning map", f"chmod +x {INSTALLED}")
    prelude = (f"NUM_CPUS={cpus}; NUM_SERVERS={servers}; BASE_PORT=27015; "
               "FIRST_GAME_CPU=2; AVAIL_GAME_CPUS=$((NUM_CPUS - 2))")
    return _render_timer(out, snippet, prelude=prelude)


def _restart_map(cpus: int, timer: Path, cwd: Path | None = None) -> tuple[dict, str]:
    text = RESTART.read_text(encoding="utf-8")
    block = _between(text, "NUM_CPUS=$(nproc --all)", "for pid in $(pgrep -f hlds_linux); do")
    assert f"CHRT_SCRIPT={INSTALLED}" in block
    block = block.replace(f"CHRT_SCRIPT={INSTALLED}", f'CHRT_SCRIPT="{timer.as_posix()}"')
    script = "\n".join([f"nproc() {{ echo {cpus}; }}", 'log() { echo "LOG $*"; }', block,
                        'for p in "${!PORT_CPU_MAP[@]}"; do echo "MAP $p ${PORT_CPU_MAP[$p]}"; done'])
    if cwd is not None:
        script = f'cd "{cwd.as_posix()}"\n' + script
    r = _bash(script)
    assert r.returncode == 0, r.stderr
    got = {}
    for line in r.stdout.splitlines():
        if line.startswith("MAP "):
            _, port, cpu = line.split()
            got[int(port)] = int(cpu)
    return got, r.stdout


def test_a_fleet_baremetal_keeps_its_map_with_the_timer_script_present(tmp_path):
    timer = _deploy_timer(tmp_path / "chrt.sh")
    got, out = _restart_map(8, timer)
    assert got == FLEET_MAP
    assert "Pin map read from" in out


def test_a_baremetal_without_a_timer_script_falls_back_to_the_fleet_map(tmp_path):
    got, out = _restart_map(8, tmp_path / "absent.sh")
    assert got == FLEET_MAP
    assert "No usable pin map" in out


def test_a_reprovisioned_baremetal_renders_the_same_map(tmp_path):
    timer = _provision_timer(tmp_path / "chrt.sh", 8, 5)
    got, _ = _restart_map(8, timer)
    assert got == FLEET_MAP


def test_chicago_ignores_the_timer_script(tmp_path):
    timer = _deploy_timer(tmp_path / "chrt.sh", "--chicago")
    got, out = _restart_map(4, timer)
    assert got == CHICAGO_MAP
    assert "Pin map read from" not in out
    # The restart's own copy must still say what the timer re-applies.
    declared = _between(timer.read_text(encoding="utf-8"), "declare -A PORT_CPU_MAP=(", ")")
    assert {int(p): int(c) for p, c in re.findall(r"\[(\d+)\]=(\d+)", declared)} == got


def test_the_lan_box_follows_its_own_seven_server_map(tmp_path):
    timer = _provision_timer(tmp_path / "chrt.sh", 32, 7)
    got, _ = _restart_map(32, timer)
    assert got == {27015 + i: 2 + i for i in range(7)}
    assert got != FLEET_MAP


def test_map_entries_are_not_globbed_against_the_working_directory(tmp_path):
    """`[27015]=2` is a bracket glob; a file named `5=2` must not replace it."""
    timer = _provision_timer(tmp_path / "chrt.sh", 32, 7)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / "5=2").write_text("")
    got, _ = _restart_map(32, timer, cwd=cwd)
    assert got == {27015 + i: 2 + i for i in range(7)}


@pytest.mark.parametrize("line", [
    "declare -A PORT_CPU_MAP=($(touch PWNED))",
    "declare -A PORT_CPU_MAP=([27015]=2-3)",
    "declare -A PORT_CPU_MAP=()",
    "declare -A PORT_CPU_MAP=([27015]=2) ; touch PWNED",
])
def test_an_unparseable_map_is_never_executed_and_falls_back(tmp_path, line):
    timer = tmp_path / "chrt.sh"
    timer.write_text(f"#!/bin/bash\n{line}\n", encoding="utf-8")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    got, out = _restart_map(8, timer, cwd=cwd)
    assert got == FLEET_MAP
    assert "No usable pin map" in out
    assert not (cwd / "PWNED").exists()
