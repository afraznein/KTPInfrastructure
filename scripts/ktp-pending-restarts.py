#!/usr/bin/env python3
"""Post to Discord when the data server has restarts waiting for an operator.

Security upgrades still install unattended, but the KTP units are no longer
restarted by them: needrestart skips the units in
/etc/needrestart/conf.d/50-ktp-no-auto-restart.conf and /usr/sbin/policy-rc.d
stops a package's own scripts from restarting the same units. So an upgrade can
leave MySQL or nginx running the old code until someone picks a time.

This runs `needrestart -b` (batch mode lists, it never restarts) and posts to the
ops-daily lane when what is pending changes, again every REMIND_DAYS while it is
still pending, and once when it clears. Pending means: a deferred KTP unit, a
newer kernel or microcode than the one running, or /run/reboot-required.

It also posts when a package that unattended-upgrades is told to skip
(/etc/apt/apt.conf.d/52ktp-unattended-mysql-blacklist, MySQL) has a newer
candidate, because that upgrade waits for someone to install it by hand. If the
drop-in is absent this part is skipped.

Exit 0: checked (posted, or nothing new to say). 1: could not post; the state
is not advanced, so the next run tries again. 2: could not check.

Config: /etc/ktp/discord-relay.conf (RELAY_URL, AUTH_SECRET, KTP_CHANNEL_OPS_DAILY),
read through ktp_alert_routing.py, which is installed beside this script.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ktp_alert_routing as routing  # noqa: E402

PRODUCER = "ktp-pending-restarts"
PIN_CONF = "/etc/needrestart/conf.d/50-ktp-no-auto-restart.conf"
RELAY_CONF = "/etc/ktp/discord-relay.conf"
STATE = "/var/lib/ktp-pending-restarts/state.json"
REBOOT_FLAG = "/run/reboot-required"
REMIND_DAYS = 7
HOLD_CONF = "/etc/apt/apt.conf.d/52ktp-unattended-mysql-blacklist"

_PIN_LINE = re.compile(r"^\$nrconf\{override_rc\}->\{qr\((.+)\)\}\s*=\s*0;\s*$", re.M)
_HOLD_BLOCK = re.compile(r"Unattended-Upgrade::Package-Blacklist\s*\{(.*?)\}\s*;", re.S)
_QUOTED = re.compile(r'"([^"]*)"')
_POLICY_VERSION = re.compile(r"^ (?:\*\*\*|   ) (\S+) -?\d+$")


def parse_batch(text: str) -> dict:
    """needrestart -b output: NEEDRESTART-<KEY>: <value>, SVC repeated per unit."""
    out: dict = {"services": [], "ksta": None, "kcur": "", "kexp": "", "ucsta": None}
    for line in text.splitlines():
        key, sep, val = line.partition(":")
        if not sep or not key.startswith("NEEDRESTART-"):
            continue
        key, val = key[len("NEEDRESTART-"):], val.strip()
        if key == "SVC" and val:
            out["services"].append(val)
        elif key in ("KSTA", "UCSTA"):
            out[key.lower()] = int(val) if val.isdigit() else None
        elif key in ("KCUR", "KEXP"):
            out[key.lower()] = val
    return out


def pinned_patterns(conf_text: str) -> list[re.Pattern]:
    """The drop-in's own regexes, so this reports exactly the units it defers."""
    return [re.compile(p) for p in _PIN_LINE.findall(conf_text)]


def held_patterns(conf_text: str) -> list[re.Pattern]:
    """The apt drop-in's Package-Blacklist entries, matched as unattended-upgrades does (re.match)."""
    text = re.sub(r"^\s*//.*$", "", conf_text, flags=re.M)
    return [re.compile(p) for block in _HOLD_BLOCK.findall(text) for p in _QUOTED.findall(block)]


def parse_installed(text: str) -> dict[str, str]:
    """dpkg-query '${db:Status-Abbrev}\\t${Package}\\t${Version}' -> installed name: version."""
    out = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("ii"):
            out[parts[1]] = parts[2]
    return out


def parse_policy(text: str) -> dict[str, dict]:
    """apt-cache policy (LC_ALL=C): per package its candidate and whether a -security pocket carries it."""
    out: dict[str, dict] = {}
    pkg, version = None, None
    for line in text.splitlines():
        if line and not line[0].isspace() and line.endswith(":"):
            pkg, version = line[:-1], None
            out[pkg] = {"candidate": "", "security": False}
            continue
        if pkg is None:
            continue
        stripped = line.strip()
        if stripped.startswith("Candidate:"):
            out[pkg]["candidate"] = stripped.split(":", 1)[1].strip()
            continue
        m = _POLICY_VERSION.match(line)
        if m:
            version = m.group(1)
        elif version and version == out[pkg]["candidate"] and "-security" in stripped:
            out[pkg]["security"] = True
    return out


def held_upgrades(installed: dict[str, str], patterns: list[re.Pattern],
                  policy: dict[str, dict], is_newer) -> list[dict]:
    held = []
    for name in sorted(installed):
        if not any(p.match(name) for p in patterns):
            continue
        cand = policy.get(name, {}).get("candidate", "")
        if not cand or cand == "(none)" or not is_newer(cand, installed[name]):
            continue
        held.append({"package": name, "installed": installed[name], "candidate": cand,
                     "security": bool(policy[name]["security"])})
    return held


def findings(batch: dict, patterns: list[re.Pattern],
             reboot_required: bool, reboot_pkgs: list[str],
             held: Optional[list[dict]] = None) -> dict:
    deferred, other = [], []
    for svc in sorted(set(batch["services"])):
        (deferred if any(p.search(svc) for p in patterns) else other).append(svc)
    kernel = None
    # 2 = ABI-compatible update, 3 = version upgrade; 0 is "could not tell", not a yes.
    if batch["ksta"] in (2, 3):
        kernel = f"running {batch['kcur'] or '?'}, installed {batch['kexp'] or '?'}"
    return {
        "deferred": deferred,
        "other": other,
        "kernel": kernel,
        "microcode": batch["ucsta"] == 2,
        "reboot_required": reboot_required,
        "reboot_pkgs": sorted(set(reboot_pkgs)),
        "held": list(held or []),
    }


def _restart_pending(f: dict) -> bool:
    return bool(f["deferred"] or f["kernel"] or f["microcode"] or f["reboot_required"])


def is_pending(f: dict) -> bool:
    # Services outside the drop-in that still wait (dbus, systemd-logind) are deferred
    # by Ubuntu's own defaults and need a reboot anyway; they ride along, never trigger.
    return _restart_pending(f) or bool(f.get("held"))


def fingerprint(f: dict) -> str:
    if not is_pending(f):
        return ""
    key = {k: f[k] for k in ("deferred", "kernel", "microcode", "reboot_required")}
    # Added only when present, so a state file written before holds existed still matches.
    if f.get("held"):
        key["held"] = sorted(f"{h['package']} {h['candidate']}" for h in f["held"])
    return json.dumps(key, sort_keys=True)


def decide(f: dict, state: dict, now: float) -> Optional[routing.Severity]:
    """WARN to post a pending set, RECOVERY when one clears, None to stay quiet."""
    fp, last_fp = fingerprint(f), state.get("fingerprint", "")
    if not fp:
        return routing.Severity.RECOVERY if last_fp else None
    if fp != last_fp:
        return routing.Severity.WARN
    try:
        last_post = float(state.get("posted_at", 0))
    except (TypeError, ValueError):
        last_post = 0.0
    return routing.Severity.WARN if now - last_post >= REMIND_DAYS * 86400 else None


def _codes(items: list[str]) -> str:
    return ", ".join(f"`{i}`" for i in items)


def build_embed(f: dict, severity: routing.Severity, host: str) -> dict:
    r = routing.route(severity, routing.Lane.OPS_DAILY)
    if severity is routing.Severity.RECOVERY:
        return routing.embed(r, f"{host}: nothing pending",
                             "Everything deferred or held earlier has been restarted or installed.",
                             footer=PRODUCER)
    lines = []
    if f["deferred"]:
        lines.append(f"**Waiting for a restart you schedule:** {_codes(f['deferred'])}")
    if f["kernel"]:
        lines.append(f"**Kernel:** {f['kernel']}. A reboot is needed to use it.")
    if f["microcode"]:
        lines.append("**CPU microcode:** a newer version is installed. A reboot is needed to load it.")
    if f["reboot_required"]:
        pkgs = f" ({_codes(f['reboot_pkgs'])})" if f["reboot_pkgs"] else ""
        lines.append(f"**Reboot requested by packages**{pkgs}.")
    if f["other"]:
        lines.append(f"Also waiting (Ubuntu defaults): {_codes(f['other'])}")
    if _restart_pending(f):
        lines.append("Security updates are installed; these keep the old code until restarted. "
                     "Restart outside match time with `systemctl restart <unit>`.")
    if f.get("held"):
        lines.append("**Upgrade available, held for a hand upgrade** (unattended-upgrades skips these):")
        for h in f["held"]:
            tag = " (security)" if h["security"] else ""
            lines.append(f"`{h['package']}` {h['installed']} \u2192 {h['candidate']}{tag}")
        lines.append("Install in a quiet window: `docs/runbooks/DATA_SERVER_CONFIG_TRAPS.md`, "
                     "\"MySQL is upgraded by hand\".")
    desc = "\n".join(lines)
    if len(desc) > 3900:
        desc = desc[:3890] + " ..."
    title = "restart pending" if _restart_pending(f) else "upgrade held for a hand install"
    return routing.embed(r, f"{host}: {title}", desc, footer=PRODUCER)


def post_embed(relay_url: str, auth_secret: str, channel_id: str, embed: dict) -> tuple[int, str]:
    req = urllib.request.Request(
        relay_url,
        data=json.dumps({"channelId": channel_id, "embeds": [embed]}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "X-Relay-Auth": auth_secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")[:500]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")[:500]
    except urllib.error.URLError as e:
        return 0, f"relay unreachable: {e.reason}"


def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def run_needrestart() -> str:
    proc = subprocess.run(["needrestart", "-b", "-r", "l"], capture_output=True,
                          text=True, timeout=600, check=False)
    if proc.returncode != 0 or "NEEDRESTART-KSTA" not in proc.stdout:
        raise RuntimeError(f"needrestart exited {proc.returncode}: {proc.stderr.strip()[:300]}")
    return proc.stdout


def _run_c(cmd: list[str]) -> str:
    env = dict(os.environ, LC_ALL="C")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} exited {proc.returncode}: {proc.stderr.strip()[:300]}")
    return proc.stdout


def run_dpkg_query() -> str:
    return _run_c(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${Package}\t${Version}\n"])


def run_apt_policy(pkgs: list[str]) -> str:
    return _run_c(["apt-cache", "policy", *pkgs])


def version_newer(a: str, b: str) -> bool:
    return subprocess.run(["dpkg", "--compare-versions", a, "gt", b], check=False).returncode == 0


def check_held(hold_conf: Path) -> list[dict]:
    """Held upgrades; empty when the drop-in is not installed. Raises when it is and apt cannot answer."""
    if not hold_conf.is_file():
        return []
    patterns = held_patterns(hold_conf.read_text(encoding="utf-8"))
    if not patterns:
        raise RuntimeError(f"no Package-Blacklist entries in {hold_conf}")
    installed = parse_installed(run_dpkg_query())
    names = sorted(n for n in installed if any(p.match(n) for p in patterns))
    if not names:
        return []
    return held_upgrades(installed, patterns, parse_policy(run_apt_policy(names)), version_newer)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print what would be posted; write nothing")
    ap.add_argument("--pin-conf", default=PIN_CONF)
    ap.add_argument("--relay-conf", default=RELAY_CONF)
    ap.add_argument("--state", default=STATE)
    ap.add_argument("--hold-conf", default=HOLD_CONF)
    args = ap.parse_args(argv)

    try:
        batch = parse_batch(run_needrestart())
        patterns = pinned_patterns(Path(args.pin_conf).read_text(encoding="utf-8"))
        held = check_held(Path(args.hold_conf))
    except (OSError, RuntimeError, subprocess.TimeoutExpired, re.error) as exc:
        print(f"{PRODUCER}: could not check: {exc}", file=sys.stderr)
        return 2
    if not patterns:
        print(f"{PRODUCER}: no override_rc entries in {args.pin_conf}", file=sys.stderr)
        return 2

    flag = Path(REBOOT_FLAG)
    pkgs_file = Path(REBOOT_FLAG + ".pkgs")
    pkgs = pkgs_file.read_text(encoding="utf-8", errors="replace").split() if pkgs_file.is_file() else []
    f = findings(batch, patterns, flag.exists(), pkgs, held)

    state_path = Path(args.state)
    state = load_state(state_path)
    now = time.time()
    severity = decide(f, state, now)
    print(f"{PRODUCER}: pending={is_pending(f)} deferred={f['deferred']} kernel={f['kernel']} "
          f"reboot_required={f['reboot_required']} "
          f"held={[h['package'] + ' ' + h['candidate'] for h in f['held']]} decision={severity.value if severity else 'quiet'}")
    if severity is None:
        return 0

    embed = build_embed(f, severity, os.uname().nodename if hasattr(os, "uname") else "data")
    if args.dry_run:
        print(json.dumps(embed, indent=2, ensure_ascii=False))
        return 0

    conf = routing.load_conf(args.relay_conf)
    relay_url = os.environ.get("RELAY_URL") or conf.get("RELAY_URL", "")
    auth = os.environ.get("AUTH_SECRET") or conf.get("AUTH_SECRET", "")
    try:
        channel = routing.resolve_channel(routing.Lane.OPS_DAILY, conf).channel_id
    except (LookupError, ValueError) as exc:
        print(f"{PRODUCER}: {exc}", file=sys.stderr)
        return 2
    if not relay_url or not auth:
        print(f"{PRODUCER}: RELAY_URL/AUTH_SECRET missing in {args.relay_conf}", file=sys.stderr)
        return 2

    status, body = post_embed(relay_url, auth, channel, embed)
    if not 200 <= status < 300:
        print(f"{PRODUCER}: post failed ({status}): {body}", file=sys.stderr)
        return 1
    save_state(state_path, {"fingerprint": fingerprint(f), "posted_at": now})
    return 0


if __name__ == "__main__":
    sys.exit(main())
