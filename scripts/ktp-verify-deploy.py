#!/usr/bin/env python3
"""KTP fleet deploy verification -- Tier 2 first cut.

Catches the 2026-04-21 `.new`-swap-didn't-happen regression class plus its
neighbors:
  - .new files lingering after a nightly restart -> swap script gap
  - Plugin/.so hash drift across instances -> manual deploy that missed a host
  - Plugin/.so missing on a host -> deploy never reached this region
  - Extra plugins/.so not in reference -> stale leftover from old plugin

Reference-host design: ATL1:27015 is the canonical baseline. Whatever's
deployed there (sha256 of every .amxx + .so under addons/ktpamx/{plugins,dlls,
modules}) is compared against every other instance in the fleet. No external
baseline manifest to maintain -- if ATL1 has a bug, the whole fleet flags
(self-correcting on the next correct deploy).

Aggregation aligned with ktp-soak-verify's Status enum:
  - GREEN: every host matches reference, zero .new files
  - YELLOW: extras on target, or per-instance reachability issues
  - RED: hash drift, missing-on-target, or .new files lingering

This is a POST-activation gate. A deliberately staged `.new` is RED too, on
every instance including the reference, because a fresh stage and a failed
swap are the same shape on disk -- read the wave ledger before believing a RED
whose only cause is new_files.

Output: JSON report to --out (or stdout if --out=-). When invoked from
ktp-soak-verify's `post-restart` suite, the JSON is parsed and rolled
into the suite's per-check rows.

Usage:
  ktp-verify-deploy [--reference <host>:<port>] [--out report.json]
                    [--scope plugins|dlls|modules|all]
                    [--include-engine]   (also check serverfiles/*.so engine + steam_api)
                    [--check-runtime]    (also rcon `amx_ktp_versions` on each instance --
                                          catches "right .amxx on disk, prior version
                                          still loaded because instance hasn't restarted";
                                          and greps each instance's live console log for
                                          the ReAPI handshake refusal)

--check-runtime compares each instance's loaded version and sha against the
REFERENCE instance, so it answers "did every instance load the same build",
never "did the intended build go live". A reference that also failed to swap
reads GREEN fleet-wide on the old one; the plugin's own version cvar read over
rcon is the only absolute answer.

--check-runtime also fails an instance RED when its live console log carries
`[ReAPI] FATAL: engine API mismatch`. That refusal leaves the module loaded
with every rh_* native stubbed, so plugins load, versions match, and `.tech`
stops pausing; the console line is the only place it shows. The live
`*-console.log` starts at the instance's last start, so a hit is from this
activation, not an older one. An unreadable log is YELLOW, never a pass.

Defaults:
  --reference     74.91.121.9:27015 (ATL1)
  --out           -                 (stdout)
  --scope         all
  --check-runtime off (extra UDP rcon traffic per instance)

Exit codes. 0 and 1 are a verdict ABOUT THE FLEET; anything higher says no
verdict was reached, and they are distinct because a run that contacted no host
must not look like a run that found nothing wrong:
  0  GREEN
  1  not GREEN (red/yellow/unreachable) -- a verdict
  2  fatal: the reference host was unreachable or returned an empty manifest,
     or --check-runtime was asked for and the reference's rcon leg failed or
     returned no plugin table, so no instance's loaded build was compared
  3  the freshness guard refused -- raised by ktp_script_freshness, not here,
     and already documented as 3 in the deploy ledger's verify leg
  4  refused before starting: a required credential is not configured

The credential is $KTP_FLEET_SSH_KEY (a per-person key, with no fallback) if set,
else $KTP_FLEET_SSH_PASSWORD, plus $KTP_RCON_PASSWORD for --check-runtime.
scripts/run-fleet-script.py supplies the passwords from ktp_hosts.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import paramiko

# Fleet-writing entry point: refuse to run from a checkout behind origin/main
# (ktp_script_freshness.py). An older copy never SEES the flags it lacks.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ktp_fleet_topology import GAME_HOSTS as _TOPOLOGY, GAME_USER  # noqa: E402
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402
from ktp_script_freshness import require_current  # noqa: E402


# ──────────────────────────────────────────────────────────────────────────
# Fleet topology — from ktp_fleet_topology.py
# ──────────────────────────────────────────────────────────────────────────

# NYC, not NY: these names are the instance labels in the verdict JSON.
GAME_HOSTS = [
    {"name": "NYC" if h.alias == "NY" else h.alias, "host": h.ip, "ports": list(h.ports)}
    for h in _TOPOLOGY
]


# A verdict about the fleet, versus no verdict at all. See the docstring.
EXIT_GREEN = 0
EXIT_NOT_GREEN = 1
EXIT_FATAL = 2
# Not ours to raise: the freshness guard does, as SystemExit(3). Named here so
# nothing in this file takes it -- the deploy ledger's verify leg reads "3 = the
# freshness guard REFUSED and the install did not take", and a second meaning
# would make that reading wrong without changing a line of it.
# (Spelled without a trailing paren on purpose: test_fleet_script_freshness.py
# locates the guard's call site as the first line whose text looks like a call
# to it, so any mention above main() reads to that test as gating before
# parse_args -- which it then reports as "--help would need the network".)
EXIT_FRESHNESS_REFUSED = 3
EXIT_NO_CREDENTIAL = 4

# label -> (env var, dotfile). The rcon one is the game-server rcon password,
# uniform fleet-wide per dodserver.cfg.
CREDENTIALS = {
    "fleet SSH password": ("KTP_FLEET_SSH_PASSWORD", "~/.ktp_fleet_ssh_password"),
    "rcon password":      ("KTP_RCON_PASSWORD", "~/.ktp_rcon_password"),
}

# Resolved by resolve_credentials() from main(), never at import. Import-time
# resolution exited before argparse could run, so `--help` was unreadable; it
# demanded the rcon password from runs that issue no rcon; and it reported only
# the first missing value, which is how the rcon leg stayed hidden behind the
# SSH one. Empty here means nothing has resolved them yet, and every path that
# needs one raises rather than connecting.
GAME_PASS = ""
GAME_KEY = ""
RCON_PASS = ""

SSH_KEY_LABEL = "fleet SSH key file"


def _lookup_secret(env_var: str, dotfile: str) -> str:
    """Env var, then ~ dotfile, else empty — never hardcoded. This file is
    TRACKED in a public repo; the pre-2026-07-07 deployed copy carried real
    values inline and was one careless `git add` from repeating the 2026-05-31
    leak."""
    val = os.environ.get(env_var, "")
    if val:
        return val
    p = os.path.expanduser(dotfile)
    if os.path.exists(p):
        try:
            with open(p) as f:
                return f.read().strip()
        except OSError:
            return ""
    return ""


def resolve_credentials(need_rcon: bool) -> list[str]:
    """Populate GAME_PASS/RCON_PASS; return the labels this invocation requires
    and could not find. An empty list means the run is fully configured.

    Returns all of them rather than exiting on the first: being stopped by the
    second credential after supplying the first is another round trip against a
    fleet already waiting on a verdict.
    """
    global GAME_PASS, GAME_KEY, RCON_PASS
    found: dict[str, str] = {}
    missing: list[str] = []
    # A configured key replaces the password outright. Falling back to it would
    # let a revoked key keep working and hide whose run this was.
    GAME_KEY = os.path.expanduser(os.environ.get("KTP_FLEET_SSH_KEY", "").strip())
    required = [] if GAME_KEY else ["fleet SSH password"]
    if GAME_KEY and not os.path.isfile(GAME_KEY):
        missing.append(SSH_KEY_LABEL)
        GAME_KEY = ""
    if need_rcon:
        required.append("rcon password")
    for label in required:
        val = _lookup_secret(*CREDENTIALS[label])
        if val:
            found[label] = val
        else:
            missing.append(label)
    GAME_PASS = found.get("fleet SSH password", "")
    RCON_PASS = found.get("rcon password", "")
    return missing

# What to walk under each instance's addons/ktpamx/. Glob patterns relative
# to the dod/ root. Engine check (serverfiles/*.so) is opt-in via --include-engine.
SCOPE_GLOBS = {
    "plugins": ["addons/ktpamx/plugins/*.amxx"],
    "dlls":    ["addons/ktpamx/dlls/*.so"],
    "modules": ["addons/ktpamx/modules/*.so"],
}
ENGINE_GLOBS = ["../engine_i486.so", "../hlds_linux", "../libsteam_api.so"]

# Paths intentionally NOT deployed to the full fleet. Missing-on-target for
# these is reported as INFO (informational, not drift). Empty on purpose:
# KTPHudObserver is enabled on every instance because the league site reads its
# feed, so a missing copy is RED even though we do not stage that plugin.
KNOWN_PARTIAL_DEPLOYS: set[str] = set()

# Same allowlist for runtime version checks, keyed on the PLUGIN_NAME a plugin
# passes to KTP_RegisterVersion ("KTP HUD Observer"), not the .amxx filename.
KNOWN_PARTIAL_RUNTIME: set[str] = set()

REAPI_FATAL = "[ReAPI] FATAL: engine API mismatch"


# ──────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────

def ssh_connect(host: str, user: str = GAME_USER, password: Optional[str] = None,
                retries: int = 3) -> Optional[paramiko.SSHClient]:
    """Connect with retry. Returns None if all attempts fail.

    None for an unreachable host is deliberate — the caller marks that instance
    unreachable. An UNRESOLVED credential is a different thing and raises: the
    old key-auth fallback here was unreachable (import-time resolution exited
    first) and would now be the quiet path a bare run takes to contact nothing.
    """
    if password is None:
        password = GAME_PASS
    if GAME_KEY:
        auth = {"key_filename": GAME_KEY, "allow_agent": False, "look_for_keys": False}
    elif password:
        auth = {"password": password}
    else:
        raise RuntimeError("fleet SSH credential not resolved — resolve_credentials() "
                           "must run before any host is contacted")
    for attempt in range(retries):
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(pinned_host_key_policy())
            ssh.connect(host, username=user, timeout=15, **auth)
            return ssh
        except Exception as e:
            if attempt == retries - 1:
                print(f"[verify-deploy] {host} unreachable after {retries} attempts: {e}",
                      file=sys.stderr)
                return None
    return None


def collect_artifacts(ssh: paramiko.SSHClient, port: int, scope: str,
                      include_engine: bool) -> dict[str, str]:
    """Return {relative_path: sha256} for every artifact under the instance.

    Relative paths are normalized: addons/ktpamx/plugins/foo.amxx (for plugins),
    addons/ktpamx/dlls/foo.so (for dlls), engine/foo.so (for engine binaries).
    """
    base = f"/home/dodserver/dod-{port}/serverfiles/dod"
    globs: list[str] = []
    if scope in ("all", "plugins"):
        globs.extend(SCOPE_GLOBS["plugins"])
    if scope in ("all", "dlls"):
        globs.extend(SCOPE_GLOBS["dlls"])
    if scope in ("all", "modules"):
        globs.extend(SCOPE_GLOBS["modules"])
    if include_engine:
        globs.extend(ENGINE_GLOBS)

    results: dict[str, str] = {}
    # Single SSH command: hash every file matching the globs.
    glob_args = " ".join(f"{base}/{g}" for g in globs)
    # Use sh -c to expand globs even when they don't match (set -- with shopt)
    cmd = (
        f"shopt -s nullglob 2>/dev/null; "
        f"for f in {glob_args}; do "
        f'  if [ -f "$f" ]; then '
        f'    h=$(sha256sum "$f" 2>/dev/null | awk \'{{print $1}}\'); '
        f'    rel="${{f#{base}/}}"; '
        f'    [ "$rel" != "$f" ] && echo "${{h}}  ${{rel}}"; '
        f'  fi; '
        f"done"
    )
    _, out, _ = ssh.exec_command(cmd, timeout=60)
    for line in out.read().decode(errors="replace").splitlines():
        line = line.strip()
        if not line or "  " not in line:
            continue
        sha, path = line.split("  ", 1)
        if len(sha) == 64:
            results[path] = sha
    return results


# ──────────────────────────────────────────────────────────────────────────
# Minimal GoldSrc UDP rcon client (inlined from tests/smoke/rcon.py).
#
# Why inlined: ktp-verify-deploy is a single-file script deployed to
# /usr/local/bin on the data server. The smoke harness's rcon.py is in a
# pytest-discovered test directory not packaged for runtime use. Inlining
# the ~80 LoC we need (challenge → rcon-quoted-pw → A2A_PRINT drain) lets
# this script stay one-file-deployable without a sys.path detour or a
# parallel /usr/local/lib/ktp/ install. If the wire format changes, both
# places need updating — the canonical reference + protocol notes live in
# tests/smoke/rcon.py.
#
# Wire format (verified against KTPReHLDS rehlds/engine/sv_main.cpp):
#   Challenge request   client -> server   \xff\xff\xff\xffchallenge rcon\n\0
#   Challenge response  server -> client   \xff\xff\xff\xffchallenge rcon <num>\n\0
#   Rcon request        client -> server   \xff\xff\xff\xffrcon <num> "<pass>" <cmd>\n\0
#   Rcon response       server -> client   \xff\xff\xff\xffl<output>\0\0
# ──────────────────────────────────────────────────────────────────────────

_RCON_PREFIX = b"\xff\xff\xff\xff"
_RCON_A2A_PRINT = ord("l")


class RconError(Exception):
    pass


@dataclass
class _RconClient:
    host: str
    port: int
    password: str
    timeout: float = 2.0
    connect_timeout: float = 5.0
    drain_timeout: float = 0.4

    def execute(self, command: str) -> str:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(self.connect_timeout)
            challenge = self._challenge(sock)
            sock.settimeout(self.timeout)
            quoted_pw = '"' + self.password.replace('"', '') + '"'
            line = f"rcon {challenge} {quoted_pw} {command}\n"
            sock.sendto(_RCON_PREFIX + line.encode("utf-8") + b"\x00", (self.host, self.port))
            return self._drain(sock)
        finally:
            sock.close()

    def _challenge(self, sock: socket.socket) -> str:
        sock.sendto(_RCON_PREFIX + b"challenge rcon\n\0", (self.host, self.port))
        data, _ = sock.recvfrom(4096)
        if not data.startswith(_RCON_PREFIX):
            raise RconError(f"challenge response missing prefix: {data!r}")
        body = data[len(_RCON_PREFIX):].rstrip(b"\x00\n").decode("utf-8", errors="replace")
        parts = body.split()
        if len(parts) < 3 or parts[0] != "challenge" or parts[1] != "rcon":
            raise RconError(f"unexpected challenge response: {body!r}")
        return parts[2]

    def _drain(self, sock: socket.socket) -> str:
        chunks: list[str] = []
        try:
            data, _ = sock.recvfrom(4096)
        except socket.timeout as exc:
            raise RconError("no rcon response within timeout") from exc
        chunks.append(self._unwrap(data))
        sock.settimeout(self.drain_timeout)
        while True:
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                break
            chunks.append(self._unwrap(data))
        return "".join(chunks)

    @staticmethod
    def _unwrap(packet: bytes) -> str:
        if not packet.startswith(_RCON_PREFIX):
            raise RconError(f"response missing prefix: {packet!r}")
        body = packet[len(_RCON_PREFIX):]
        if not body or body[0] != _RCON_A2A_PRINT:
            raise RconError(f"response missing A2A_PRINT 'l' byte: {packet!r}")
        return body[1:].rstrip(b"\x00").decode("utf-8", errors="replace")


def collect_runtime_versions(host: str, port: int, password: Optional[str] = None,
                             timeout: float = 4.0) -> dict[str, dict[str, str]]:
    """Run `amx_ktp_versions` rcon, return {plugin_display_name: {version, sha, build_time}}.

    Output format from `ktp_version_reporter.inc:110-128` is fixed-column
    (`%-32s %-14s %-10s %s`) — but `%-Ns` minimum-pads not truncates, so the
    SHA column overflows when builds are `-dirty`. Plugin names contain spaces
    ("KTP Match Handler", "KTP HUD Observer"), so split-by-whitespace from
    the right works cleanest: the last 3 tokens are space-free (version, sha,
    build_time), everything before is the name.

    `timeout` bounds the RESPONSE-packet receive phase only (passed through
    to `_RconClient.timeout`). The challenge phase has its own internal
    `connect_timeout` (5.0s default in `_RconClient`) and the post-response
    drain has `drain_timeout` (0.4s default). Worst-case per-instance wall
    time is therefore `connect_timeout + timeout + drain_timeout` ≈ 9.4s
    when defaults are used and the host stalls. For 24 sequential instances
    this caps the run at ~3.75 minutes.

    Raises RconError on connectivity / protocol failure, and on an unresolved
    password — an empty one would authenticate nothing and come back as a
    protocol error from the host.
    """
    if password is None:
        password = RCON_PASS
    if not password:
        raise RconError("rcon password not resolved — resolve_credentials(need_rcon=True) "
                        "must run before any rcon query")
    client = _RconClient(host=host, port=port, password=password, timeout=timeout)
    output = client.execute("amx_ktp_versions")
    return _parse_amx_ktp_versions(output)


def _parse_amx_ktp_versions(output: str) -> dict[str, dict[str, str]]:
    plugins: dict[str, dict[str, str]] = {}
    in_table = False
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Separator line: `--------------------------------  ...` flips us
        # into in_table=True. Column-header line ("Name  Version  SHA  …")
        # appears BEFORE the separator, so the `if not in_table` guard below
        # already skips it — no explicit header-keyword check needed.
        # (Earlier draft had a header-keyword check; removed because a
        # future plugin display name happening to contain "Name", "Version",
        # AND "SHA" would have been silently dropped.)
        if stripped.startswith("---"):
            in_table = True
            continue
        # Footer: `Total: N KTP plugin(s) loaded`
        if stripped.startswith("Total:"):
            in_table = False
            continue
        if not in_table:
            continue
        # Plugin row — last 3 tokens are version, sha, build_time; rest is name.
        parts = stripped.rsplit(maxsplit=3)
        if len(parts) != 4:
            continue
        name, version, sha, build_time = parts
        plugins[name] = {"version": version, "sha": sha, "build_time": build_time}
    return plugins


def reapi_fatal_probe_cmd(port: int) -> str:
    """Count REAPI_FATAL in the instance's live console log(s).

    `*-console.log`, never `dodserver-console.log`: only 27015's carries that
    name, the others are dodserver2..5. Rotated logs do not match the glob.
    """
    logs = f"/home/dodserver/dod-{port}/log/console/*-console.log"
    return (f"set -- {logs}; "
            f'if [ ! -f "$1" ]; then echo KTP_NOLOG; '
            f"else echo KTP_COUNT $(cat \"$@\" | grep -cF '{REAPI_FATAL}'); fi")


def parse_reapi_fatal_probe(output: str) -> tuple[Optional[int], Optional[str]]:
    """(count, None) when the log was read, else (None, why it could not be)."""
    for line in output.splitlines():
        line = line.strip()
        if line == "KTP_NOLOG":
            return None, "no live console log found"
        if line.startswith("KTP_COUNT "):
            try:
                return int(line.split()[1]), None
            except (IndexError, ValueError):
                return None, f"unparseable probe output: {line!r}"
    return None, "console-log probe printed no verdict"


def reapi_fatal_count(ssh: paramiko.SSHClient, port: int) -> tuple[Optional[int], Optional[str]]:
    try:
        _, out, _ = ssh.exec_command(reapi_fatal_probe_cmd(port), timeout=30)
        return parse_reapi_fatal_probe(out.read().decode(errors="replace"))
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


def list_new_files(ssh: paramiko.SSHClient, port: int) -> list[str]:
    """List any *.new files lingering — these indicate a swap-script gap."""
    base = f"/home/dodserver/dod-{port}/serverfiles"
    cmd = (
        f"find {base}/dod/addons/ktpamx -name '*.new' 2>/dev/null; "
        f"find {base} -maxdepth 1 -name '*.new' 2>/dev/null"
    )
    _, out, _ = ssh.exec_command(cmd, timeout=20)
    paths = [l.strip() for l in out.read().decode().splitlines() if l.strip()]
    # Trim the prefix for readability.
    return [p.replace(base + "/", "") for p in paths]


# ──────────────────────────────────────────────────────────────────────────
# Verification
# ──────────────────────────────────────────────────────────────────────────

def verify_fleet(reference: str, scope: str, include_engine: bool,
                 check_runtime: bool = False) -> dict:
    """Build reference manifest from <ref_host>:<ref_port>, diff every other
    instance against it, return aggregated report.

    `check_runtime=True` adds a per-instance `amx_ktp_versions` rcon query
    + drift check against the reference instance. This catches the failure
    mode where disk has the right .amxx but the running KTPAMXX has the
    PRIOR build still loaded (e.g., plugin .new staged but instance hasn't
    restarted since — disk-side check passes, runtime-side fails).
    """
    ref_host, ref_port = reference.split(":")
    ref_port = int(ref_port)

    print(f"[verify-deploy] reference: {ref_host}:{ref_port}", file=sys.stderr)
    ssh = ssh_connect(ref_host)
    if ssh is None:
        return {"error": f"reference host {ref_host} unreachable"}
    ref_manifest = collect_artifacts(ssh, ref_port, scope, include_engine)
    ref_new = list_new_files(ssh, ref_port)
    ssh.close()

    print(f"[verify-deploy] reference manifest: {len(ref_manifest)} files",
          file=sys.stderr)
    if not ref_manifest:
        return {"error": f"reference {reference} returned empty manifest"}

    # Reference runtime versions — only fetched if --check-runtime. The rcon
    # query is independent of SSH, so we hit the reference's UDP port directly.
    ref_runtime: dict[str, dict[str, str]] = {}
    ref_runtime_error: Optional[str] = None
    if check_runtime:
        try:
            ref_runtime = collect_runtime_versions(ref_host, ref_port)
            print(f"[verify-deploy] reference runtime: {len(ref_runtime)} plugins via amx_ktp_versions",
                  file=sys.stderr)
        except Exception as e:
            ref_runtime_error = f"{type(e).__name__}: {e}"
        # A wrong rcon password answers "Bad rcon_password." with no table, so an
        # empty parse is as much a failure as an exception.
        if ref_runtime_error is None and not ref_runtime:
            ref_runtime_error = ("reference answered amx_ktp_versions with no plugin "
                                 "table (wrong rcon password, or nothing loaded)")
        if ref_runtime_error:
            print(f"[verify-deploy] reference runtime FAILED: {ref_runtime_error}",
                  file=sys.stderr)

    # Iterate every host × port (except the reference).
    instances: dict[str, dict] = {}
    ref_label = None
    for h in GAME_HOSTS:
        ssh = ssh_connect(h["host"])
        if ssh is None:
            for port in h["ports"]:
                label = f"{h['name']}{port - 27014}"
                instances[label] = {"status": "unreachable", "reason": "ssh failed"}
            continue
        for port in h["ports"]:
            label = f"{h['name']}{port - 27014}"
            is_ref = (h["host"] == ref_host and port == ref_port)
            if is_ref:
                ref_label = label

            try:
                manifest = collect_artifacts(ssh, port, scope, include_engine)
                new_files = list_new_files(ssh, port)
            except Exception as e:
                instances[label] = {"status": "error", "reason": str(e)}
                continue

            inst_data = {
                "status": "green",
                "files_count": len(manifest),
                "missing": [],         # in ref, not in target (RED)
                "missing_partial": [], # in ref, not in target, but on KNOWN_PARTIAL_DEPLOYS allowlist (INFO)
                "drift": [],           # in both, hash differs (RED)
                "extra": [],           # in target, not in ref (YELLOW)
                "new_files": new_files,
            }

            ref_paths = set(ref_manifest.keys())
            tgt_paths = set(manifest.keys())

            for p in sorted(ref_paths - tgt_paths):
                if p in KNOWN_PARTIAL_DEPLOYS:
                    inst_data["missing_partial"].append(p)
                else:
                    inst_data["missing"].append(p)
            for p in sorted(tgt_paths - ref_paths):
                inst_data["extra"].append(p)
            for p in sorted(ref_paths & tgt_paths):
                if ref_manifest[p] != manifest[p]:
                    inst_data["drift"].append({
                        "path": p,
                        "expected_sha": ref_manifest[p][:16],
                        "actual_sha": manifest[p][:16],
                    })

            # Per-instance runtime version check (opt-in via --check-runtime).
            # Only useful if reference's own runtime query succeeded.
            if check_runtime and ref_runtime:
                inst_data["runtime_drift"] = []          # version mismatch (RED)
                inst_data["runtime_missing"] = []        # in ref, not in target (RED — plugin failed to load)
                inst_data["runtime_missing_partial"] = []# in ref, not in target, allowlisted (INFO)
                inst_data["runtime_extra"] = []          # in target, not in ref (YELLOW)
                inst_data["runtime_count"] = 0
                inst_data["runtime_error"] = None

                # Reference compares against itself trivially (always empty
                # diffs). Reuse `ref_runtime` instead of issuing a duplicate
                # rcon query against the same host:port.
                tgt_runtime: Optional[dict[str, dict[str, str]]] = None
                if is_ref:
                    tgt_runtime = ref_runtime
                    inst_data["runtime_count"] = len(ref_runtime)
                else:
                    try:
                        tgt_runtime = collect_runtime_versions(h["host"], port)
                        inst_data["runtime_count"] = len(tgt_runtime)
                    except Exception as e:
                        inst_data["runtime_error"] = f"{type(e).__name__}: {e}"

                if tgt_runtime is not None:
                    ref_names = set(ref_runtime.keys())
                    tgt_names = set(tgt_runtime.keys())
                    for name in sorted(ref_names - tgt_names):
                        if name in KNOWN_PARTIAL_RUNTIME:
                            inst_data["runtime_missing_partial"].append(name)
                        else:
                            inst_data["runtime_missing"].append(name)
                    for name in sorted(tgt_names - ref_names):
                        inst_data["runtime_extra"].append(name)
                    for name in sorted(ref_names & tgt_names):
                        rv = ref_runtime[name]
                        tv = tgt_runtime[name]
                        if rv["version"] != tv["version"] or rv["sha"] != tv["sha"]:
                            inst_data["runtime_drift"].append({
                                "plugin": name,
                                "expected_version": rv["version"],
                                "actual_version": tv["version"],
                                "expected_sha": rv["sha"],
                                "actual_sha": tv["sha"],
                            })

            # Independent of the reference: a refused handshake on the reference
            # itself still loads the same plugin table everywhere.
            reapi_red = reapi_yellow = False
            if check_runtime:
                count, err = reapi_fatal_count(ssh, port)
                inst_data["reapi_fatal"] = count
                inst_data["reapi_fatal_error"] = err
                reapi_red = bool(count)
                reapi_yellow = err is not None

            # Status classification — KNOWN_PARTIAL_DEPLOYS missing doesn't
            # count toward drift severity (it's expected partial coverage).
            # Runtime drift (version mismatch on a loaded plugin) is RED;
            # runtime_error is YELLOW (rcon may be transiently flaky).
            runtime_red = (
                check_runtime and ref_runtime and (
                    inst_data.get("runtime_drift") or inst_data.get("runtime_missing")
                )
            )
            runtime_yellow = (
                check_runtime and ref_runtime and (
                    inst_data.get("runtime_extra") or inst_data.get("runtime_error")
                )
            )

            if (new_files or inst_data["missing"] or inst_data["drift"] or runtime_red
                    or reapi_red):
                inst_data["status"] = "red"
            elif inst_data["extra"] or runtime_yellow or reapi_yellow:
                inst_data["status"] = "yellow"
            else:
                inst_data["status"] = "green"
            # Reference instance is by definition "green" — it's the baseline.
            if is_ref:
                inst_data["status"] = "green"
                inst_data["is_reference"] = True
                # But record any .new files at the reference itself as RED:
                # the reference shouldn't have unswapped artifacts either.
                if new_files or reapi_red:
                    inst_data["status"] = "red"
                elif reapi_yellow:
                    inst_data["status"] = "yellow"

            instances[label] = inst_data
        ssh.close()

    # Aggregate
    overall = "green"
    counts = defaultdict(int)
    for label, d in instances.items():
        s = d.get("status", "unknown")
        counts[s] += 1
        if s == "red":
            overall = "red"
        elif s == "yellow" and overall != "red":
            overall = "yellow"
        elif s in ("unreachable", "error") and overall == "green":
            overall = "yellow"

    report = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reference": {
            "host": ref_host, "port": ref_port, "label": ref_label,
            "manifest_size": len(ref_manifest),
            "lingering_new_files": ref_new,
        },
        "scope": scope,
        "include_engine": include_engine,
        "check_runtime": check_runtime,
        "overall": overall,
        "counts": dict(counts),
        "instances": instances,
    }
    if check_runtime:
        report["reference"]["runtime_plugins"] = sorted(ref_runtime.keys())
        report["reference"]["runtime_error"] = ref_runtime_error
        if ref_runtime_error:
            # The full report is kept so the soak suite can still name the cause.
            report["overall"] = "red"
            report["error"] = ("--check-runtime was asked for and no instance's loaded "
                               f"build was compared: {ref_runtime_error}")
    return report


# ──────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────

def main() -> int:
    # Whole docstring, not its first paragraph: the exit-code table is the part a
    # caller has to read to tell "no host was contacted" from "the fleet is not
    # GREEN", and truncating it left that reachable only by opening the file.
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reference", default="74.91.121.9:27015",
                    help="<host>:<port> to use as the canonical baseline (default: ATL1)")
    ap.add_argument("--scope", choices=["plugins", "dlls", "modules", "all"], default="all")
    ap.add_argument("--include-engine", action="store_true",
                    help="Also verify engine_i486.so + hlds_linux + libsteam_api.so")
    ap.add_argument("--check-runtime", action="store_true",
                    help="Also query `amx_ktp_versions` rcon on each instance and "
                         "diff loaded plugin versions against the reference. "
                         "Catches the disk-OK-but-not-yet-restarted-since-deploy gap. "
                         "Relative to the reference, not to the intended build.")
    ap.add_argument("--out", default="-",
                    help="Output JSON path (default: - = stdout)")
    args = ap.parse_args()
    require_current(__file__, also=["ktp_hostkeys.py", "ktp_fleet_topology.py"],
                    purpose="issue the verdict a wave is judged by")

    # Before anything else that could be mistaken for work. Every wave is signed
    # off against this script's verdict, so "no credential" has to be its own
    # exit code and its own banner: the 2026-10-26 run printed one line, the
    # exit code was not distinguishable from a verdict, and the fleet was one
    # trusted exit status away from being reported healthy on a run that
    # contacted nothing.
    missing = resolve_credentials(need_rcon=args.check_runtime)
    if missing:
        print("[verify-deploy] REFUSING TO RUN — NO HOST WAS CONTACTED AND NO "
              "VERDICT WAS REACHED.", file=sys.stderr)
        for label in missing:
            if label == SSH_KEY_LABEL:
                print("[verify-deploy]   $KTP_FLEET_SSH_KEY names a file that does not "
                      "exist, and a configured key has no password fallback",
                      file=sys.stderr)
                continue
            env_var, dotfile = CREDENTIALS[label]
            print(f"[verify-deploy]   missing {label}: set ${env_var} or write it "
                  f"to {dotfile}", file=sys.stderr)
        print(f"[verify-deploy] exit {EXIT_NO_CREDENTIAL} — this is NOT a green "
              "fleet. scripts/run-fleet-script.py supplies the SSH password from "
              "ktp_hosts.", file=sys.stderr)
        return EXIT_NO_CREDENTIAL

    report = verify_fleet(args.reference, args.scope, args.include_engine,
                          check_runtime=args.check_runtime)

    out_text = json.dumps(report, indent=2)
    if args.out == "-":
        print(out_text)
    else:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(out_text)
        print(f"[verify-deploy] report saved: {args.out}", file=sys.stderr)

    # Print a short human summary to stderr regardless
    overall = report.get("overall", "?").upper()
    counts = report.get("counts", {})
    print(f"\n[verify-deploy] overall={overall} {dict(counts)}", file=sys.stderr)
    if "error" in report:
        print(f"[verify-deploy] FATAL: {report['error']}", file=sys.stderr)
        return EXIT_FATAL
    return EXIT_GREEN if overall == "GREEN" else EXIT_NOT_GREEN


if __name__ == "__main__":
    sys.exit(main())
