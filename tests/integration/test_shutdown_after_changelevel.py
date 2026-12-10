"""Boot, change map, quit: the server must exit cleanly, with no core.

KTPAMXX#211 fixed a crash at a console `quit`: Host_ShutdownServer freed entity
private data, then the same frame's SV_Frame_RH still ran plugin tasks, and
stats_logging's capture tasks read a freed capture area through
dodx_area_get_data. The fleet hit it once, when LinuxGSM's console `quit`
arrived in the first frame after a map load, where the load's long frame leaves
many tasks due at once.

This test reproduces that order on its own hlds_linux, never the session
server: changelevel over rcon, wait for the reply (sent once the load is done),
then write `quit` to the server's console at once. The engine refuses `quit`
over rcon, so the console is the only path, and it is the one the fleet uses.
It cannot force a task into the exact shutdown frame, so a pass on one cycle is
not proof; KTP_QUIT_SMOKE_CYCLES repeats boot, changelevel and quit.

On a core older than the fix the test is a non-strict xfail: it runs and
reports, but a crash there is the known bug, not a regression. The runner
mirrors the fleet (sync-runner-stack.py), so this becomes a hard check once the
fixed core is staged on the runner or the fleet activates it.
"""
from __future__ import annotations

import os
import platform
import subprocess
import time
from pathlib import Path

import pytest

from smoke.boot_subprocess import (
    _build_hlds_argv, _free_udp_port, _ld_library_path, _terminate,
    resolve_test_rcon_password)
from smoke.rcon import RconError
from smoke.server_handle import ServerHandle

from ._timing import scaled
from .test_map_change_plugin_state import MAP, _core_build, _report

# KTPAMXX build carrying #211 (SV_Frame_RH skips tasks on an inactive server,
# dodx PDATA_USABLE). The PR branch built as 6091; its merge on main is 6092.
CORE_BUILD_WITH_SHUTDOWN_GUARD = 6091


def _cycles() -> int:
    try:
        return max(1, int(os.environ.get("KTP_QUIT_SMOKE_CYCLES", "3")))
    except ValueError:
        return 3


def _spawn_with_console(sf: Path, argv: list[str], log_file: Path) -> subprocess.Popen:
    # boot_subprocess._spawn closes stdin; this needs it open to type `quit`.
    env = dict(os.environ)
    ld = _ld_library_path(sf, wsl_form=False)
    env["LD_LIBRARY_PATH"] = f"{ld}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else ld
    return subprocess.Popen(argv, cwd=str(sf), stdin=subprocess.PIPE,
                            stdout=log_file.open("wb"), stderr=subprocess.STDOUT,
                            env=env, preexec_fn=os.setsid)


def _new_cores(pid: int) -> list[Path]:
    # core_pattern on the data server is /tmp/core.%e.%p.%t; the pid keeps this
    # to our own instance, never a core some other process left behind.
    return sorted(p for p in Path("/tmp").glob(f"core.hlds_linux.{pid}.*")
                  if not p.name.endswith((".bt", ".reported")))


def _tail(path: Path, secret: str, n: int = 60) -> str:
    # The console echoes every rcon line with its password, and failure text
    # lands in the uploaded Allure results, which the runner's log mask does not cover.
    try:
        text = "\n".join(path.read_text(errors="replace").splitlines()[-n:])
    except OSError:
        return "<no log>"
    return text.replace(secret, "<rcon password>")


def test_quit_right_after_changelevel_exits_cleanly(hlds, request):
    # `hlds` is requested only so the session fixtures stage test_server.cfg
    # and the plugin inis this instance boots with; that server is not touched.
    if platform.system() != "Linux":
        pytest.skip("needs hlds_linux run directly so its console, exit status and /tmp core are ours")
    sf_env = os.environ.get("KTP_HLDS_SERVERFILES")
    if not sf_env:
        pytest.skip("test requires KTP_HLDS_SERVERFILES to boot its own instance")
    sf = Path(sf_env).resolve()
    password = resolve_test_rcon_password()
    xfail_applied = False

    for cycle in range(1, _cycles() + 1):
        port = _free_udp_port()
        log_file = sf / f"quit-smoke-{port}.log"
        argv = _build_hlds_argv(sf, map_name=MAP, port=port, maxplayers=13,
                                rcon_password=password, server_cfg="test_server.cfg",
                                extra_args=[])
        proc = _spawn_with_console(sf, argv, log_file)
        handle = ServerHandle(host="127.0.0.1", port=port, rcon_password=password)
        try:
            handle.wait_ready(timeout=scaled(120.0), poll_interval=0.5)

            build = _core_build(_report(handle, sf))
            if build < CORE_BUILD_WITH_SHUTDOWN_GUARD and not xfail_applied:
                request.applymarker(pytest.mark.xfail(
                    strict=False,
                    reason=f"runner core build {build} predates the KTPAMXX#211 shutdown guard "
                           f"({CORE_BUILD_WITH_SHUTDOWN_GUARD}+); a crash here is the known bug"))
                xfail_applied = True

            # Let stats_logging's repeating capture tasks arm and run on the first map.
            time.sleep(3.0)
            assert proc.poll() is None, f"cycle {cycle}: server died before the changelevel"

            try:
                handle.rcon(f"changelevel {MAP}", timeout=scaled(60.0))
            except RconError as ex:
                pytest.fail(f"cycle {cycle}: changelevel got no reply ({ex}); "
                            f"log tail:\n{_tail(log_file, password)}")
            proc.stdin.write(b"quit\n")
            proc.stdin.flush()

            try:
                rc = proc.wait(timeout=scaled(30.0))
            except subprocess.TimeoutExpired:
                pytest.fail(f"cycle {cycle}: server did not exit within the timeout after quit; "
                            f"log tail:\n{_tail(log_file, password)}")

            cores = _new_cores(proc.pid)
            assert rc >= 0, (f"cycle {cycle}: hlds_linux was killed by signal {-rc} on quit "
                             f"(cores: {[str(c) for c in cores]}); log tail:\n{_tail(log_file, password)}")
            assert not cores, (f"cycle {cycle}: quit left a core {[str(c) for c in cores]}; "
                               f"log tail:\n{_tail(log_file, password)}")
        finally:
            _terminate(proc)
