"""Both ktp-apply-chrt.sh generators render one template, and the result runs.

They once carried two hand-copied heredocs and drifted: only the provisioner's
re-asserted the performance governor, while the live hosts came from the other
one. Each generator's own render lines are run here, with only the install path
pointed at a temp file, and the rendered script is then executed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
TEMPLATE = ROOT / "scripts" / "ktp-apply-chrt.sh.in"
DEPLOY = ROOT / "scripts" / "deploy-chrt-service.sh"
PROVISION = ROOT / "provision" / "provision-gameserver.sh"
INSTALLED = "/usr/local/bin/ktp-apply-chrt.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt",
                                reason="needs a POSIX bash")


def _between(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i:text.index(end, i) + len(end)]


def _render(snippet: str, out: Path, prelude: str = "", args=()) -> str:
    script = "\n".join(["set -e", "log_info() { :; }", "log_error() { echo \"$1\" >&2; }",
                        f'CHRT_TEMPLATE="{TEMPLATE.as_posix()}"', prelude,
                        snippet.replace(INSTALLED, out.as_posix())])
    subprocess.run(["bash", "-c", script, "_", *args], check=True, timeout=30)
    return out.read_text()


def _deploy_render(out: Path, *args) -> str:
    text = DEPLOY.read_text(encoding="utf-8")
    snippet = _between(text, "CHICAGO=false", f"chmod +x {INSTALLED}")
    snippet = snippet.replace('CHRT_TEMPLATE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/'
                              'ktp-apply-chrt.sh.in"', "")
    return _render(snippet, out, args=args)


def _provision_render(out: Path, cpus: int, servers: int) -> str:
    text = PROVISION.read_text(encoding="utf-8")
    snippet = _between(text, '# Build the port->CPU pinning map', f"chmod +x {INSTALLED}")
    prelude = (f"NUM_CPUS={cpus}; NUM_SERVERS={servers}; BASE_PORT=27015; "
               "FIRST_GAME_CPU=2; AVAIL_GAME_CPUS=$((NUM_CPUS - 2))")
    return _render(snippet, out, prelude=prelude)


def _assert_valid(path: Path, rendered: str) -> None:
    assert "@CPU_" not in rendered
    assert "scaling_governor" in rendered
    assert rendered.index("scaling_governor") < rendered.index("pgrep -f hlds_linux")
    subprocess.run(["bash", "-n", str(path)], check=True)


def test_deploy_renders_the_baremetal_map(tmp_path):
    out = tmp_path / "chrt.sh"
    rendered = _deploy_render(out)
    _assert_valid(out, rendered)
    assert "[27015]=2 [27016]=5 [27017]=4 [27018]=3 [27019]=7" in rendered


def test_deploy_chicago_map_names_only_the_four_instances_it_runs(tmp_path):
    out = tmp_path / "chrt.sh"
    rendered = _deploy_render(out, "--chicago")
    _assert_valid(out, rendered)
    assert "[27018]=0" in rendered and "27019" not in rendered


@pytest.mark.parametrize("cpus,servers,expect", [
    (8, 5, "[27015]=2 [27016]=5 [27017]=4 [27018]=3 [27019]=7"),
    (4, 4, "[27015]=1 [27016]=2 [27017]=3 [27018]=0"),
])
def test_provision_renders_the_same_template(tmp_path, cpus, servers, expect):
    out = tmp_path / "chrt.sh"
    rendered = _provision_render(out, cpus, servers)
    _assert_valid(out, rendered)
    assert expect in rendered


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="as root the governor write would be real")
def test_the_rendered_script_runs_quietly_where_it_cannot_set_the_governor(tmp_path):
    """No cpufreq (a VPS guest) or no write access must not log an error every run."""
    out = tmp_path / "chrt.sh"
    _deploy_render(out)
    r = subprocess.run(["bash", str(out)], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, PATH="/usr/bin:/bin"))
    assert r.returncode == 0
    assert r.stderr == ""
