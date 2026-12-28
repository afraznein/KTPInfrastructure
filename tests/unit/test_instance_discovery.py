"""The per-host scripts agree on which ~/dod-<port> directories are instances.

The restart counts every hlds_linux on the box while it waits for the stops. An
instance it does not know about keeps that count above zero, and the timeout
force-kills it without ever starting it again. So a seven-server LAN box needs
all seven found, and the four- and five-server fleet hosts must see no change.

The whole restart template runs here against a fake home: every command that
could reach a real process, crontab or network is a stub ahead of PATH.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
SCRIPTS = ROOT / "scripts"
RESTART = SCRIPTS / "ktp-scheduled-restart.sh.example"
BASH = shutil.which(os.environ.get("KTP_TEST_BASH", "bash"))
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")

CHICAGO = list(range(27015, 27019))
BAREMETAL = list(range(27015, 27020))
LAN = list(range(27015, 27022))
STRAYS = ["dod-27015.bak", "dod-27020-old", "dod-27016.new", "dod-2701", "dod-270150"]

# What the fleet's hosts ran before the LAN box had seven servers.
FLEET_GLOB = "~/dod-2701*"

STUBS = {
    "pgrep": '''case "$*" in
  "-c hlds_linux") ls "$HOME/running" | wc -l ;;
  "-cf "*) echo 0 ;;
  *"-port "*) n="${*##*-port }"; [ -e "$HOME/running/${n% }" ] ;;
esac''',
    "pkill": 'echo "pkill $*" >> "$HOME/calls"; rm -f "$HOME"/running/*',
    "crontab": '''if [ "$1" = -l ]; then cat "$HOME/cron"
else t=$(cat ${1#-}); printf '%s\\n' "$t" > "$HOME/cron"; fi''',
    "sleep": 'exec /bin/sleep 0.2',
    "curl": "exit 0",
    "sudo": "exit 0",
    "hostname": "echo 192.0.2.1",
    "nproc": "echo 8",
}
INSTANCE = '''#!/bin/bash
echo "$1 {port}" >> "$HOME/calls"
case "$1" in
  stop) rm -f "$HOME/running/{port}" ;;
  start) touch "$HOME/running/{port}" ;;
esac
'''


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _home(tmp_path: Path, ports, disabled=(), strays=()) -> Path:
    home = tmp_path / "home"
    (home / "running").mkdir(parents=True)
    _write(home / "calls", "")
    _write(home / "cron", "* * * * * ~/dod-27015/dodserver monitor\n")
    for name, body in STUBS.items():
        _write(home / "bin" / name, f"#!/bin/bash\n{body}\n")
    for port in ports:
        inst = home / f"dod-{port}"
        n = port - 27014
        _write(inst / ("dodserver" if n == 1 else f"dodserver{n}"), INSTANCE.format(port=port))
        _write(inst / "lgsm/modules/command_monitor.sh", "#!/bin/bash\n:\n")
        (inst / "lgsm/lock").mkdir()
        _write(inst / "serverfiles/engine_i486.so.new", "engine")
        if port in disabled:
            _write(inst / ".ktp-disabled", "")
        else:
            _write(home / "running" / str(port), "")
    for name in strays:
        _write(home / name / "serverfiles/engine_i486.so.new", "engine")
    return home


def _bash(home: Path, script: str, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, HOME=home.as_posix(), DOD_HOME=home.as_posix(),
               KTP_WARMUP_DIR=(home / "none").as_posix())
    return subprocess.run([BASH, "-c", 'PATH="$(cd ~/bin && pwd):$PATH"\n' + script, "_", *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env, timeout=120)


def _restart(home: Path):
    r = _bash(home, 'bash "$1"', RESTART.as_posix())
    calls = (home / "calls").read_text(encoding="utf-8").splitlines()
    by_verb = {}
    for line in calls:
        verb, _, rest = line.partition(" ")
        by_verb.setdefault(verb, []).append(rest)
    return r, by_verb


def _discovery_block() -> str:
    text = RESTART.read_text(encoding="utf-8")
    start = text.index("PORTS=()\nSKIPPED=()")
    return text[start:text.index("NUM_SERVERS=", start)]


def _discovered(home: Path, block: str) -> str:
    r = _bash(home, block + '\necho "${PORTS[*]} | ${SKIPPED[*]}"')
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize("ports,disabled", [
    (CHICAGO, ()), (BAREMETAL, ()), (BAREMETAL, (27019,)),
])
def test_a_fleet_host_finds_exactly_what_it_found_before(tmp_path, ports, disabled):
    home = _home(tmp_path, ports, disabled)
    block = _discovery_block()
    before = re.sub(r"for dir in .*; do", f"for dir in {FLEET_GLOB}; do", block)
    assert before != block
    want = " ".join(str(p) for p in ports if p not in disabled)
    assert _discovered(home, block) == _discovered(home, before)
    assert _discovered(home, block) == f"{want} | {' '.join(map(str, disabled))}".strip()


@pytest.mark.parametrize("ports", [CHICAGO, BAREMETAL, LAN], ids=["four", "five", "seven"])
def test_the_restart_stops_swaps_and_starts_every_instance_gracefully(tmp_path, ports):
    home = _home(tmp_path, ports)
    r, calls = _restart(home)
    names = [str(p) for p in ports]
    assert "pkill" not in calls, r.stdout
    assert sorted(calls["stop"]) == names
    assert calls["start"] == names
    assert sorted(p.name for p in (home / "running").iterdir()) == names
    for port in ports:
        assert (home / f"dod-{port}/serverfiles/engine_i486.so").exists()
        assert not (home / f"dod-{port}/serverfiles/engine_i486.so.new").exists()
    assert f"{len(ports)}/{len(ports)} servers running" in r.stdout
    assert r.returncode == 0, r.stdout + r.stderr
    assert "monitor" in (home / "cron").read_text(encoding="utf-8")


def test_a_disabled_instance_is_left_alone_above_27019_too(tmp_path):
    home = _home(tmp_path, LAN, disabled=(27021,))
    r, calls = _restart(home)
    assert calls["start"] == [str(p) for p in LAN[:-1]]
    assert "27021" not in calls["stop"]
    assert (home / "dod-27021/serverfiles/engine_i486.so.new").exists()
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_stray_directory_is_not_an_instance(tmp_path):
    home = _home(tmp_path, BAREMETAL, strays=STRAYS)
    r, calls = _restart(home)
    assert calls["start"] == [str(p) for p in BAREMETAL]
    assert r.returncode == 0, r.stdout + r.stderr
    for name in STRAYS:
        assert (home / name / "serverfiles/engine_i486.so.new").exists()


def test_the_post_swap_check_sees_a_leftover_on_the_seventh_and_no_stray(tmp_path):
    home = _home(tmp_path, LAN, strays=STRAYS)
    r = _bash(home, 'bash "$1"', (SCRIPTS / "ktp-verify-post-swap.sh").as_posix())
    assert "instances checked: 7" in r.stdout
    assert sorted(re.findall(r"UNSWAPPED: \[([^]]+)\]", r.stdout)) == [str(p) for p in LAN]


def test_the_monitor_check_covers_the_seventh_and_no_stray(tmp_path):
    home = _home(tmp_path, LAN, strays=STRAYS)
    r = _bash(home, 'bash "$1"', (SCRIPTS / "ktp-monitor-patch-check.sh").as_posix())
    assert re.findall(r"^dod-(\S+): parse=OK", r.stdout, re.M) == [str(p) for p in LAN]
    assert "instances: 7\n" in r.stdout


@pytest.mark.parametrize("ports,disabled", [(CHICAGO, ()), (BAREMETAL, (27019,)), (LAN, (27021,))])
def test_the_snapshot_counts_the_same_instances(tmp_path, ports, disabled):
    home = _home(tmp_path, ports, disabled, strays=STRAYS)
    text = (SCRIPTS / "fleet-drift-snapshot.sh").read_text(encoding="utf-8")
    start = text.index('echo "dod-dirs:')
    r = _bash(home, text[start:text.index('echo ""', start)])
    assert r.stdout.split() == ["dod-dirs:", str(len(ports)), "ktp-disabled:", str(len(disabled))]


def test_the_lan_guides_hand_check_names_all_seven(tmp_path):
    home = _home(tmp_path, LAN, strays=STRAYS)
    text = (ROOT / "docs/LAN_SETUP.md").read_text(encoding="utf-8")
    snippet = re.search(r'^for d in [^\n]*command_monitor\.sh.*?done$', text, re.M | re.S)
    r = _bash(home, snippet.group(0))
    assert r.stdout.splitlines() == [f"OK dod-{p}" for p in LAN]
