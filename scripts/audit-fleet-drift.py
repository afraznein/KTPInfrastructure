"""
KTP fleet drift audit.

Runs scripts/fleet-drift-snapshot.sh on every fleet host in parallel,
groups facts by (section, key), flags any key where hosts disagree, and
produces a markdown report. Intended to be run weekly or after any
production-tuning session to catch silent drift between the live fleet
and the documented state.

Usage:
    python3 audit-fleet-drift.py [--out report.md] [--include-ignored]
                                 [--state FILE] [--alert-discord]

Dependencies: paramiko.

Exit (the fleet standard, scripts/README.md "Exit codes"):
    0 = every host snapshotted, no baremetal or repo-vs-fleet drift
    1 = drift found, every host snapshotted
    2 = could not look: a host's snapshot failed, or the audit could not run
        (missing config, no snapshot at all). Drift on the hosts that WERE
        reached is still reported. Until 2026-11-30 this script exited 2 for
        drift and 1 for its own failure.

Design notes:
- A "fact" is (section, key, value) where key is "line content before =" for
  key=value sections, or the line itself for list-only sections (GRUB cmdline,
  CPU idle states, etc.).
- Every host's snapshot is redacted by shape the moment it lands (see
  scripts/audit_redact.py). This report is published to a public GitHub issue
  by .github/workflows/fleet-audit.yml and written 0644 to /var/log, and it
  captures root's crontab and /etc/rc.local verbatim.
- IGNORED_KEYS covers things expected to differ per-host (IP, UUID, iface name).
- Chicago VPS is flagged separately because its topology differs from baremetals
  (no isolcpus, different kernel params, etc.) — drift within the baremetal
  group is the high-signal comparison.
- An `expected-*.conf` that is MISSING a key checks nothing for that key and
  says so nowhere — a stale `expected-sysctls.conf` once omitted
  `kernel.watchdog` for weeks, and the report read `sysctl: 0` on every run,
  indistinguishable from every host being correct. This is an allow-list gate:
  it is blind to removals, and it flags only entries that are PRESENT and
  disagree. Adding a new tunable to the fleet means adding it to the matching
  `expected-*.conf` in the same change, not trusting that a clean report means
  nothing changed.

Deployment:
- .github/workflows/fleet-audit.yml runs this weekly on the data server's
  self-hosted runner from a fresh checkout of the reviewed commit. The old
  /opt/ktp-infra cron is retired; docs/runbooks/FLEET_AUDIT_ACCESS.md has why.
- --state persists repo-drift items between runs so the gate and
  --alert-discord see only what is NEW since the last run.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import io
import json
import os
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import paramiko

# Loaded by absolute path: pytest and the `--state` cron both reach this file
# without scripts/ on sys.path, and a silent ImportError here would publish the
# unredacted report.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402
from audit_redact import redact_diagnostic, redact_snapshot  # noqa: E402
import ktp_exit_codes  # noqa: E402
import ktp_fleet_topology as _fleet_topology  # noqa: E402

# The report is UTF-8 whatever the console's codepage is. reconfigure() in
# preference to a fresh TextIOWrapper: wrapping .buffer leaves the old wrapper
# unreferenced, and collecting it closes the fd out from under the caller.
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
elif hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

SNAPSHOT_SCRIPT = Path(__file__).with_name('fleet-drift-snapshot.sh')
# Uploaded and run alongside the snapshot rather than folded into it. The patch
# check is also the thing an operator runs by hand after `update-lgsm`, and its
# exit code is the point there; keeping one file means the weekly audit and that
# manual run can never disagree about what "patched" means. It emits its own
# `=== LINUXGSM MONITOR ===` section, so it parses as ordinary snapshot facts.
MONITOR_CHECK_SCRIPT = Path(__file__).with_name('ktp-monitor-patch-check.sh')
EXPECTED_SYSCTLS = Path(__file__).resolve().parent.parent / 'provision' / 'expected-sysctls.conf'
EXPECTED_BINARIES = Path(__file__).resolve().parent.parent / 'provision' / 'expected-binaries.conf'
EXPECTED_CMDLINE = Path(__file__).resolve().parent.parent / 'provision' / 'expected-cmdline.conf'
EXPECTED_TIMERS = Path(__file__).resolve().parent.parent / 'provision' / 'expected-timers.conf'
EXPECTED_RC_LOCAL = Path(__file__).resolve().parent.parent / 'provision' / 'expected-rc-local.conf'
KNOWN_DIFFERENCES = Path(__file__).resolve().parent.parent / 'provision' / 'known-host-differences.conf'

# Fleet config is loaded from an external JSON file at runtime (never
# committed — see `scripts/audit-fleet.json.example` for the schema).
#
# Default path: /etc/ktp/audit-fleet.json (mode 600, root-owned).
# Override via env var KTP_AUDIT_FLEET_CONFIG.
#
# Each entry:
#   name         — human-readable host label (used in reports + state keys)
#   host         — IP or DNS name for SSH
#   user         — SSH user
#   password     — SSH password (or null if using key-based auth; see `key_filename`)
#   key_filename — optional path to SSH private key (used instead of password)
#   group        — 'baremetal' or 'vps' (scopes expected-*.conf overrides)
#   sample_port  — dod-NNNNN instance used for per-port checks (default 27015;
#                  override per-host to sidestep a canary occupying 27015)
#   ports        — optional: every instance on the host. The HLTV pairing check
#                  uses it, else the dod-NNNNN directories the snapshot found.
#   hltv_alias   — optional: the host's hltv_friendly prefix (ATL, NY, ...).
#                  Without it, the prefix most of the host's instances carry.
def load_fleet_config():
    config_path = Path(os.environ.get('KTP_AUDIT_FLEET_CONFIG',
                                      '/etc/ktp/audit-fleet.json'))
    if not config_path.exists():
        print(f'ERROR: fleet config not found at {config_path}', file=sys.stderr)
        print(f'Copy scripts/audit-fleet.json.example to {config_path} (or set',
              file=sys.stderr)
        print(f'KTP_AUDIT_FLEET_CONFIG) and fill in real credentials.',
              file=sys.stderr)
        sys.exit(ktp_exit_codes.COULD_NOT_LOOK)
    try:
        data = json.loads(config_path.read_text())
    except Exception as e:
        print(f'ERROR: parsing fleet config {config_path}: {e}', file=sys.stderr)
        sys.exit(ktp_exit_codes.COULD_NOT_LOOK)
    hosts = data.get('hosts')
    if not isinstance(hosts, list) or not hosts:
        print(f'ERROR: {config_path} missing non-empty "hosts" array', file=sys.stderr)
        sys.exit(ktp_exit_codes.COULD_NOT_LOOK)
    for h in hosts:
        h.setdefault('sample_port', 27015)
    return hosts


HOSTS = load_fleet_config()

# Keys we expect to differ per host — suppress from drift report.
IGNORED_KEYS = {
    'HOST > hostname',
    'HOST > boot-time',
    'HOST > cpu-cores',          # Chicago 4 vs baremetal 8 expected
    'HOST > mem-total-kb',       # Denver 16GB vs others 32GB expected
    'HOST > cpu-model',          # Denver has older Xeon E3-1240 V2
    'HOST > cpu-microcode',      # same root cause as cpu-model — Denver's older Xeon
    'SYSCTL (KTP-relevant) > net.ipv4.udp_mem',  # auto-scales with RAM
    'SYSCTL (KTP-relevant) > net.netfilter.nf_conntrack_max',  # auto-scales with RAM
    'KTP SAMPLE PORT > port',    # per-host override to dodge canary ports
}

# Same job as IGNORED_KEYS, but fnmatch globs. A LIST_SECTIONS fact IS its own
# key, so a fact whose *content* is per-host by construction can never be named
# by a literal string — every host contributes a different one.
IGNORED_KEY_PATTERNS = (
    'GRUB CMDLINE > root=UUID=*',    # root filesystem UUID, one distinct value per host
    'GRUB CMDLINE > BOOT_IMAGE=*',   # kernel image path; /boot vs / depends on the /boot layout
    'HLTV RECORDER PAIRING > *',     # per instance by design; judged by compute_hltv_pairing
)


def is_ignored_key(qualified_key):
    """True if `SECTION > key` is expected to differ per host."""
    if qualified_key in IGNORED_KEYS:
        return True
    return any(fnmatch.fnmatchcase(qualified_key, pat) for pat in IGNORED_KEY_PATTERNS)


# Sections whose facts go through normalize_list_fact before comparison.
NORMALIZED_LIST_SECTIONS = {
    '/etc/rc.local (non-comment, sorted)',
}

# enp1s0f0 / enp2s0f0 / eth0 — the same tuning line on a differently-named NIC.
_IFACE_RE = re.compile(r'\b(?:enp\d+s\d+(?:f\d+)?|eno\d+|ens\d+|eth\d+)\b')
# A whole argument that is one quoted variable: "$IFACE" vs $IFACE.
_QUOTED_VAR_RE = re.compile(r'(?<![\\\w])"(\$[A-Za-z_][A-Za-z0-9_]*)"')
# Rendering: a fact made OF a control character is otherwise an invisible table row.
_CTRL_RE = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')


def normalize_list_fact(section, line):
    """Canonicalise a LIST_SECTIONS fact so cosmetic per-host variation stops
    reading as drift.

    Only transformations that cannot change what the line *does* belong here.
    Interface renaming and quote/indent style qualify; a guard that is present
    on one host and absent on another does not, and is left visible.
    """
    if section not in NORMALIZED_LIST_SECTIONS:
        return line
    line = _IFACE_RE.sub('$IFACE', line)
    line = _QUOTED_VAR_RE.sub(r'\1', line)
    return ' '.join(line.split())


def visible(text):
    """Escape control characters for markdown rendering.

    The one genuinely-real host-to-host item found in the 2026-08-24 audit was a
    stray 0x01 in Atlanta's and Dallas's /proc/cmdline — and it rendered as an
    empty table cell, which is the one presentation that hides a real finding.
    """
    return _CTRL_RE.sub(lambda m: f'\\x{ord(m.group()):02x}', text)


# Sections where every line is a standalone fact (no key=value split).
#
# NOTE on the host-to-host drift sections (compute_drift / render_drift_section,
# used for "Baremetal-only drift" and "Fleet-wide drift"): for these sections the
# "key" IS the full line, so IGNORED_KEYS can only suppress a line that is
# byte-identical across hosts — it cannot suppress a line that legitimately
# differs per host in its *content* (a UUID, an interface name, indentation from
# a differently-styled script). Three such classes were found in the 2026-08-24
# audit and are now suppressed at their source rather than in a reader's head:
#   - GRUB CMDLINE `root=UUID=...` / `BOOT_IMAGE=...` — one distinct line per
#     host by construction. Handled by IGNORED_KEY_PATTERNS.
#   - /etc/rc.local NIC-name lines (`enp1s0f0` / `enp2s0f0` / `eth0`) — same
#     tuning line, different interface name. Handled by normalize_list_fact.
#   - /etc/rc.local indentation and quoting — Chicago wraps its NOTRACK block in
#     `if command -v iptables; then ... fi` and writes $IFACE unquoted; the raw
#     lines then read as absent on both sides. Handled by normalize_list_fact.
#     (The NOTRACK rules themselves are identical on all five hosts: `iptables
#     -t raw -S` returns the same two -A lines everywhere, checked 2026-08-24.)
#
# What deliberately still shows: a guard, a loop or a whole tuning line that is
# present on one host and absent on another. Chicago legitimately lacks the IRQ
# smp_affinity loop, and that is a fact worth seeing.
#
# One structural caveat that no filter removes: a divergence in a list section
# produces one item per distinct variant, not one per divergence — three hosts
# writing a cron line three ways is 3 items, each reported as present-here /
# absent-there. Read the count as "distinct variants", never as "problems".
#
# The repo-vs-fleet sections further down (sysctl/binary/cmdline/timer/rc.local)
# remain the authoritative correctness check.
LIST_SECTIONS = {
    'GRUB CMDLINE',
    'CPU GOVERNOR (distinct values)',
    'CPU IDLE STATE DISABLES',
    'KTP SYSTEMD TIMERS',
    'DODSERVER CRONTAB (non-comment, sorted)',
    '/etc/rc.local (non-comment, sorted)',
    '/etc/sysctl.conf (non-comment, sorted)',
    'HLTV RECORDER PAIRING',
}


def snapshot_payload(out, err):
    """Everything run_snapshot hands back, redacted.

    This is the only door the fleet's raw text comes through, which is why the
    redaction sits here rather than at the report writer: the report is one of
    four things built from this text (report, Discord delta, state file, the
    CI artifact), and redacting the report alone would still publish the rest.
    """
    return redact_snapshot(out), (redact_diagnostic(err).strip() or None)


def run_snapshot(host_info):
    """Run the snapshot script on one host, return (name, snapshot_text, error)."""
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(pinned_host_key_policy())
    try:
        connect_kwargs = {
            'hostname': host_info['host'],
            'username': host_info['user'],
            'timeout': 15,
        }
        if host_info.get('key_filename'):
            connect_kwargs['key_filename'] = host_info['key_filename']
        elif host_info.get('password'):
            connect_kwargs['password'] = host_info['password']
        # else: paramiko falls back to agent + ~/.ssh/id_* discovery
        ssh.connect(**connect_kwargs)
        sftp = ssh.open_sftp()
        sftp.put(str(SNAPSHOT_SCRIPT), '/tmp/_fleet_snapshot.sh')
        sftp.put(str(MONITOR_CHECK_SCRIPT), '/tmp/_ktp_monitor_check.sh')
        sftp.close()
        # Normalize line endings in case SFTP introduced CRLF
        ssh.exec_command(
            'sed -i "s/\\r$//" /tmp/_fleet_snapshot.sh /tmp/_ktp_monitor_check.sh',
            timeout=15)
        # Pass the sample port via env var — snapshot script uses it for
        # per-port binary checks. Default matches the script's own default.
        port = host_info.get('sample_port', 27015)
        # `;` not `&&`: the monitor check exits 1 when it finds an unpatched or
        # unparseable instance, which is a finding to report, not a reason to
        # drop the host's whole snapshot.
        _, stdout, stderr = ssh.exec_command(
            f'KTP_SAMPLE_PORT={port} bash /tmp/_fleet_snapshot.sh; '
            f'bash /tmp/_ktp_monitor_check.sh',
            timeout=120)
        out = stdout.read().decode(errors='replace')
        err = stderr.read().decode(errors='replace')
        ssh.close()
        return (host_info['name'],) + snapshot_payload(out, err)
    except Exception as e:
        try:
            ssh.close()
        except Exception:
            pass
        return (host_info['name'], '',
                f'SSH/snapshot failed: {redact_diagnostic(str(e))}')


def parse_snapshot(text):
    """Parse snapshot text → {section: [(key, value)]}.

    For list-only sections, value is None and key is the line verbatim.
    For key=value sections, key and value are split on the first '=' (or ':').
    """
    sections = {}
    current = None
    buf = []

    def flush():
        if current is None:
            return
        facts = []
        for line in buf:
            line = line.rstrip()
            if not line:
                continue
            if current in LIST_SECTIONS:
                facts.append((line, None))
            else:
                # key=value or key: value
                m = re.match(r'^([^=:]+?)\s*[=:]\s*(.*)$', line)
                if m:
                    facts.append((m.group(1).strip(), m.group(2).strip()))
                else:
                    facts.append((line, None))
        sections[current] = facts

    for line in text.splitlines():
        m = re.match(r'^=== (.+?) ===$', line)
        if m:
            flush()
            current = m.group(1).strip()
            buf = []
        else:
            if current is not None:
                buf.append(line)
    flush()
    return sections


def compute_drift(host_snapshots, hosts_subset=None):
    """Build a nested dict: {section: {key: {value: [hosts]}}}.

    For list sections, key IS the line and value is None (so we're measuring
    presence/absence). For key=value, we group values across hosts per key.

    List-section facts pass through normalize_list_fact first, so a line that
    differs only in NIC name or quoting style is one key rather than two.

    If hosts_subset is provided, only facts from those hosts contribute.
    """
    drift = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    if hosts_subset is None:
        all_hosts = list(host_snapshots.keys())
    else:
        all_hosts = [h for h in hosts_subset if h in host_snapshots]

    # Collect union of all sections across hosts in subset
    sections_seen = set()
    for host in all_hosts:
        sections_seen.update(host_snapshots.get(host, {}).keys())

    for section in sorted(sections_seen):
        # Normalised facts per host, and the union of keys across the subset
        per_host = {}
        keys_seen = set()
        for host in all_hosts:
            facts = [(normalize_list_fact(section, k), v)
                     for k, v in host_snapshots.get(host, {}).get(section, [])]
            per_host[host] = facts
            keys_seen.update(k for k, _ in facts)

        for key in keys_seen:
            for host in all_hosts:
                value = None
                present = False
                for k, v in per_host[host]:
                    if k == key:
                        present = True
                        value = v if v is not None else '<present>'
                        break
                if not present:
                    value = '<absent>'
                drift[section][key][value].append(host)

    return drift


def load_expected_sysctls(path):
    """Parse `provision/expected-sysctls.conf` into {group: {key: value}}.

    Returns a dict keyed by section name ('default', 'baremetal', 'vps').
    Missing sections are returned as empty dicts. Keys not specified in a
    group section fall back to 'default'.
    """
    groups = {'default': {}, 'baremetal': {}, 'vps': {}}
    if not path.exists():
        return groups

    current = 'default'
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('[') and line.endswith(']'):
            current = line[1:-1].strip()
            if current not in groups:
                groups[current] = {}
            continue
        m = re.match(r'^([^=]+?)\s*=\s*(.*)$', line)
        if m:
            groups[current][m.group(1).strip()] = m.group(2).strip()
    return groups


def load_expected_list(path):
    """Parse a list-style expected-state file (one fact per line, [group] sections).

    Returns {group: [line, ...]}. Used for sections where each line IS the fact
    (GRUB CMDLINE flags, systemd timer names, rc.local content) — as opposed
    to key=value sysctl/binary configs.

    Lines starting with # are comments. `[group]` headers switch scope.
    """
    groups = {'default': [], 'baremetal': [], 'vps': []}
    if not path.exists():
        return groups

    current = 'default'
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('[') and line.endswith(']'):
            current = line[1:-1].strip()
            if current not in groups:
                groups[current] = []
            continue
        groups[current].append(line)
    return groups


def load_known_differences(path):
    """`provision/known-host-differences.conf` as {'SECTION > line': {host, ...}}.

    A line before any [host] header is an error: it would name no host and
    suppress nothing, which reads the same as a declaration that works.
    """
    known = defaultdict(set)
    if not path.exists():
        return {}
    host = None
    for n, raw in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('[') and line.endswith(']'):
            host = line[1:-1].strip()
        elif host and ' > ' in line:
            known[line].add(host)
        else:
            raise ValueError(f'{path.name}:{n}: want `SECTION > line` under a [host] header')
    return dict(known)


def is_declared(qualified_key, value_map, known):
    """True while every host that has this line is a host it is declared for."""
    return (set(value_map) <= {'<present>', '<absent>'}
            and bool(value_map.get('<present>'))
            and set(value_map['<present>']) <= known.get(qualified_key, set()))


def compute_repo_list_drift(host_snapshots, host_groups, expected_by_group, section_name):
    """For list-section snapshots (GRUB CMDLINE, KTP SYSTEMD TIMERS, etc.),
    check each expected line is present on each host of the matching group.

    Returns list of (host, expected_line, '<present>', actual) where actual is
    '<absent>' if missing. Extra lines on the host that aren't in expected are
    ignored — we only enforce presence of the expected set, not exclusivity.
    """
    drift = []
    for host, snap in host_snapshots.items():
        group = host_groups.get(host, 'default')
        expected_lines = list(expected_by_group.get('default', []))
        expected_lines.extend(expected_by_group.get(group, []))

        # Live facts: list-section stores (line, None) per line
        live = {k for k, v in snap.get(section_name, [])}

        for exp_line in expected_lines:
            if exp_line not in live:
                drift.append((host, exp_line, '<present>', '<absent>'))

    return drift


def compute_repo_glob_drift(host_snapshots, host_groups, expected_by_group, section_name):
    """Like compute_repo_list_drift, but each expected "line" is a fnmatch
    glob pattern. Drift = no live line matches the pattern.

    Used for /etc/rc.local where legitimate per-host variation (NIC names,
    shell-style differences) makes literal-line matching too strict. Patterns
    encode the *intent* (e.g. `*ethtool -G*rx 4096 tx 4096*`) so a match is
    independent of NIC name or exact wrapping.
    """
    drift = []
    for host, snap in host_snapshots.items():
        group = host_groups.get(host, 'default')
        patterns = list(expected_by_group.get('default', []))
        patterns.extend(expected_by_group.get(group, []))

        live_lines = [k for k, v in snap.get(section_name, [])]

        for pat in patterns:
            matched = any(fnmatch.fnmatchcase(line, pat) for line in live_lines)
            if not matched:
                drift.append((host, pat, '<any line matching>', '<no match>'))

    return drift


def compute_repo_drift(host_snapshots, host_groups, expected_by_group, section_name):
    """Compare each host's live values (from one snapshot section) against
    the expected-state file. Returns a list of (host, key, expected, actual).

    Used for both sysctl and binary md5 comparisons — the format is identical
    (sectioned key=value file + per-section fact list in the snapshot).
    """
    drift = []
    for host, snap in host_snapshots.items():
        group = host_groups.get(host, 'default')
        # Merge default + group-specific, group wins
        expected = dict(expected_by_group.get('default', {}))
        expected.update(expected_by_group.get(group, {}))

        live = {}
        for k, v in snap.get(section_name, []):
            if v is not None:
                live[k] = v

        for key, exp_val in expected.items():
            actual = live.get(key)
            if actual is None:
                drift.append((host, key, exp_val, '<absent>'))
            elif actual.strip() != exp_val.strip():
                drift.append((host, key, exp_val, actual))

    return drift


HLTV_SECTION = 'HLTV RECORDER PAIRING'
# First HLTV proxy port; the proxies follow the game instances in inventory order.
HLTV_BASE_PORT = 27020
_FRIENDLY_RE = re.compile(r'^([A-Za-z]+)(\d+)$')


def parse_hltv_pairing(facts):
    """Snapshot lines -> ({port: {key: value} or None}, [instance dirs]).

    Last occurrence wins and keys are case-insensitive, as the plugin reads
    them. An `ini-missing` instance maps to None.
    """
    per_port, dirs = {}, []
    for line, _ in facts:
        port, sep, rest = line.partition('|')
        if not sep:
            continue
        if rest == 'dir':
            dirs.append(port)
        elif rest == 'ini-missing':
            per_port[port] = None
        else:
            key, eq, value = rest.partition('=')
            entry = per_port.setdefault(port, {})
            if eq and entry is not None:
                entry[key.strip().lower()] = value.strip()
    return per_port, dirs


def _host_prefix(h, per_port, ports):
    """The inventory's hltv_alias, else the prefix a strict majority carries."""
    if h.get('hltv_alias'):
        return h['hltv_alias']
    seen = []
    for p in ports:
        m = _FRIENDLY_RE.match((per_port.get(str(p)) or {}).get('hltv_friendly', ''))
        if m:
            seen.append(m.group(1))
    for prefix in set(seen):
        if seen.count(prefix) * 2 > len(seen):
            return prefix
    return None


def _topology_ports(h):
    """The host's instance ports from ktp_fleet_topology, matched by address; None if unknown.

    Ports taken from the directories a snapshot found shift every later host's
    mapping when one instance is missing, and nothing names the missing one.
    """
    if _fleet_topology is None:
        return None
    for g in _fleet_topology.GAME_HOSTS:
        if h.get('host') and h.get('host') == g.ip:
            return list(g.ports)
    return None


def compute_hltv_pairing(hosts, host_snapshots, base_port=HLTV_BASE_PORT, judged=None):
    """Check every instance's hltv_port/hltv_friendly against the fleet's order.

    The mapping is derived, never tabled: instance k (0-based; hosts in
    inventory order, ports ascending) pairs with base_port + k and is
    friendly <host prefix><n>, n its 1-based position on its host. Ports come
    from the inventory, else the fleet topology, else the snapshot's directories.

    Returns (findings, unchecked): findings are (host, key, expected, actual);
    unchecked says why some instances could not be judged. If `judged` is a set,
    the names of the hosts whose instances were judged are added to it.
    """
    findings, unchecked, plans = [], [], []
    index = 0
    for h in hosts:
        name = h['name']
        snap = host_snapshots.get(name)
        looked = snap is not None and HLTV_SECTION in snap
        if snap is not None and not looked:
            unchecked.append(f'{name}: snapshot has no {HLTV_SECTION} section')
        per_port, dirs = parse_hltv_pairing(snap.get(HLTV_SECTION, []) if looked else [])
        if h.get('ports'):
            ports = sorted(int(p) for p in h['ports'])
        elif _topology_ports(h):
            ports = sorted(_topology_ports(h))
        elif looked:
            ports = sorted(int(d) for d in dirs if d.isdigit())
        else:
            unchecked.append(f'{name}: instance list unknown (no `ports` in the inventory '
                             'and no snapshot), so no later host can be mapped either')
            break
        if looked and not ports:
            unchecked.append(f'{name}: no instances found')
        plans.append((h, looked, per_port, dirs, ports, index))
        index += len(ports)

    prefixes = {h['name']: _host_prefix(h, per_port, ports)
                for h, looked, per_port, _, ports, _ in plans}
    taken = [p for p in prefixes.values() if p]

    for h, looked, per_port, dirs, ports, start in plans:
        if not looked:
            continue
        name = h['name']
        if judged is not None:
            judged.add(name)
        prefix = prefixes[name]
        own = prefix is not None and taken.count(prefix) == 1
        for pos, port in enumerate(ports):
            label = f'dod-{port}'
            want_port = str(base_port + start + pos)
            want_friendly = f'{prefix if own else "<host prefix>"}{pos + 1}'
            if str(port) not in dirs:
                findings.append((name, f'{label} instance', '<present>', '<absent>'))
                continue
            entry = per_port.get(str(port), {})
            if entry is None:
                findings.append((name, f'{label} hltv_recorder.ini', '<present>', '<absent>'))
                continue
            got_port = entry.get('hltv_port')
            if got_port is None:
                findings.append((name, f'{label} hltv_port', want_port, '<absent>'))
            elif not (got_port.isdigit() and 1024 <= int(got_port) <= 65535):
                findings.append((name, f'{label} hltv_port', want_port, f'<invalid> {got_port}'))
            elif str(int(got_port)) != want_port:
                findings.append((name, f'{label} hltv_port', want_port, got_port))

            got_friendly = entry.get('hltv_friendly')
            if not got_friendly:
                findings.append((name, f'{label} hltv_friendly', want_friendly, '<absent>'))
            elif not own:
                findings.append((name, f'{label} hltv_friendly', want_friendly,
                                 f'{got_friendly} (no prefix unique to this host)'))
            elif got_friendly != want_friendly:
                findings.append((name, f'{label} hltv_friendly', want_friendly, got_friendly))
    return findings, unchecked


def render_hltv_pairing_section(findings, unchecked, checked):
    out = ['## HLTV recorder pairing',
           "Each instance's `hltv_recorder.ini` `hltv_port` and `hltv_friendly` against the "
           f'mapping derived from the inventory: HLTV ports from {HLTV_BASE_PORT} in host and '
           'instance order, friendly `<host prefix><instance number>`. A wrong pair sends '
           "`.hltvrestart`, the health check and the match-window lines to another server's proxy.",
           '']
    for why in unchecked:
        out.append(f'- ⚠ could not check: {why}')
    if unchecked:
        out.append('')
    if not findings:
        out.append(f'_All {checked} instance(s) checked match._')
        out.append('')
        return out
    out.append(f'**{len(findings)} pairing items:**')
    out.append('')
    out.append('| Host | Key | Expected | Actual |')
    out.append('|------|-----|----------|--------|')
    for host, key, exp, actual in findings:
        out.append(f'| {host} | `{visible(key)}` | `{visible(exp)}` | `{visible(actual)}` |')
    out.append('')
    return out


def render_repo_drift_section(title, intro, drift_items, expected_by_group, expected_path):
    out = [f'## {title}']
    out.append(intro)
    out.append('')

    n_expected = sum(len(v) for v in expected_by_group.values())
    if n_expected == 0:
        out.append(f'_No expected-state file loaded (expected: `{expected_path}`)._')
        out.append('')
        return out

    if not drift_items:
        out.append(f'_All live fleet values match `{expected_path.name}` ({n_expected} keys checked)._')
        out.append('')
        return out

    out.append(f'**{len(drift_items)} drift items:**')
    out.append('')
    by_key = defaultdict(list)
    for host, key, exp, actual in drift_items:
        by_key[key].append((host, exp, actual))

    out.append('| Key | Host | Expected | Actual |')
    out.append('|-----|------|----------|--------|')
    for key in sorted(by_key):
        for host, exp, actual in sorted(by_key[key]):
            out.append(f'| `{key}` | {host} | `{exp}` | `{actual}` |')
    out.append('')
    return out


def render_drift_section(title, drift, intro=None, include_ignored=False, known=None):
    """Render a markdown section for one drift computation."""
    out = [f'## {title}']
    if intro:
        out.append(intro)
    out.append('')

    drift_items = []
    ignored_items = []
    declared = 0
    for section, key_map in drift.items():
        for key, value_map in key_map.items():
            if len(value_map) > 1:
                qualified_key = f'{section} > {key}'
                if is_ignored_key(qualified_key):
                    ignored_items.append((section, key, value_map))
                elif is_declared(qualified_key, value_map, known or {}):
                    declared += 1
                    ignored_items.append((section, key, value_map))
                else:
                    drift_items.append((section, key, value_map))

    if not drift_items:
        out.append('_No unexpected drift._')
        out.append('')
    else:
        out.append(f'**{len(drift_items)} drift items:**')
        out.append('')
        for section, key, value_map in sorted(drift_items):
            out.append(f'### {section} > `{visible(key)}`')
            sorted_values = sorted(value_map.items(), key=lambda x: -len(x[1]))
            out.append('')
            out.append('| Value | Hosts |')
            out.append('|-------|-------|')
            for val, hosts in sorted_values:
                hosts_fmt = ', '.join(hosts)
                out.append(f'| `{visible(val)}` | {hosts_fmt} |')
            out.append('')

    if include_ignored and ignored_items:
        out.append(f'<details><summary>Ignored by rule ({len(ignored_items)})</summary>')
        out.append('')
        out.append('| Key | Values |')
        out.append('|-----|--------|')
        for section, key, value_map in sorted(ignored_items):
            vals = '; '.join(
                f'{visible(val)} ({", ".join(hosts)})'
                for val, hosts in sorted(value_map.items(), key=lambda x: -len(x[1]))
            )
            out.append(f'| `{section} > {visible(key)}` | {vals} |')
        out.append('')
        out.append('</details>')
        out.append('')

    total_keys = sum(len(key_map) for key_map in drift.values())
    matching = total_keys - len(drift_items) - len(ignored_items)
    out.append(f'_Matching: {matching} / {total_keys}. Ignored-by-rule: {len(ignored_items) - declared}. '
               f'Declared in `{KNOWN_DIFFERENCES.name}`: {declared}._')
    out.append('')

    return out, drift_items


def render_report(host_snapshots, errors, include_ignored=False, hltv=None):
    """Render group-aware markdown report.

    Comparing baremetals against the Chicago VPS is mostly noise (different
    topology: no isolcpus, different kernel params, eth0 vs enp1s0f0 etc.).
    So we split drift into:
      1. Baremetals vs each other (high signal)
      2. All hosts together (also shows baremetal-vs-VPS divergence for completeness)
    """
    out = []
    out.append(f'# KTP Fleet Drift Audit — {datetime.now().strftime("%Y-%m-%d %H:%M ET")}')
    out.append('')
    for h in HOSTS:
        # No address. The report is published to a public GitHub issue and a
        # world-readable artifact, and where a host lives is not a drift fact.
        out.append(f'- **{h["name"]}** [{h["group"]}]')
    out.append('')

    if errors:
        out.append('## ⚠ Snapshot failures')
        for name, err in errors.items():
            out.append(f'- **{name}**: {err}')
        out.append('')

    # 1. Baremetal-only drift — the high-signal comparison
    baremetals = [h['name'] for h in HOSTS if h['group'] == 'baremetal']
    known = load_known_differences(KNOWN_DIFFERENCES)
    bm_drift = compute_drift(host_snapshots, baremetals)
    bm_lines, bm_items = render_drift_section(
        f'Baremetal-only drift ({len(baremetals)} hosts)',
        bm_drift,
        intro=f'Comparing baremetals only: {", ".join(baremetals)}. This is the primary signal — baremetals should be tuned identically. /etc/rc.local facts are shown normalised (NIC name -> $IFACE, quoting and indentation collapsed), so a line here may not be byte-identical to the file.',
        include_ignored=include_ignored, known=known,
    )
    out.extend(bm_lines)

    # 2. Fleet-wide drift (baremetals + VPS) — informational, lots of expected VPS differences
    fleet_drift = compute_drift(host_snapshots)
    fleet_lines, fleet_items = render_drift_section(
        'Fleet-wide drift (includes VPS vs baremetal topology differences)',
        fleet_drift,
        intro='Includes Chicago VPS, which has expected topology differences from the baremetals (no isolcpus, different kernel params, eth0 vs enpNsNfN NIC naming, etc). Useful for completeness but most items here are not actionable.',
        include_ignored=include_ignored, known=known,
    )
    out.extend(fleet_lines)

    # 3. Repo-vs-fleet sysctl drift
    host_groups = {h['name']: h['group'] for h in HOSTS}
    expected_sysctls = load_expected_sysctls(EXPECTED_SYSCTLS)
    sysctl_drift = compute_repo_drift(
        host_snapshots, host_groups, expected_sysctls,
        section_name='SYSCTL (KTP-relevant)'
    )
    sysctl_lines = render_repo_drift_section(
        'Repo-vs-fleet sysctl drift',
        'Compares live fleet sysctl values against `provision/expected-sysctls.conf` (declarative source of truth). If the fleet agreed internally but all hosts drifted from the repo, this is the section that catches it.',
        sysctl_drift, expected_sysctls, EXPECTED_SYSCTLS,
    )
    out.extend(sysctl_lines)

    # 4. Repo-vs-fleet binary md5 drift
    #    Section header is port-agnostic; the port each host was sampled at
    #    lives in the `KTP SAMPLE PORT` section (configurable per-host in
    #    the orchestrator, so canary-occupied ports can be skipped).
    expected_binaries = load_expected_sysctls(EXPECTED_BINARIES)
    binary_drift = compute_repo_drift(
        host_snapshots, host_groups, expected_binaries,
        section_name='KTP BINARIES md5'
    )
    binary_lines = render_repo_drift_section(
        'Repo-vs-fleet binary md5 drift',
        'Compares live KTP binary md5s against `provision/expected-binaries.conf`. Each host is sampled at its configured `sample_port` (default 27015, overridable per-host when a canary occupies 27015).',
        binary_drift, expected_binaries, EXPECTED_BINARIES,
    )
    out.extend(binary_lines)

    # 5. Repo-vs-fleet GRUB cmdline drift
    expected_cmdline = load_expected_list(EXPECTED_CMDLINE)
    cmdline_drift = compute_repo_list_drift(
        host_snapshots, host_groups, expected_cmdline,
        section_name='GRUB CMDLINE'
    )
    cmdline_lines = render_repo_drift_section(
        'Repo-vs-fleet GRUB cmdline drift',
        'Compares live `/proc/cmdline` against `provision/expected-cmdline.conf`. Only checks for presence of the expected KTP-relevant flags — per-host flags (BOOT_IMAGE, root=UUID, legacy console tweaks) are ignored. Missing an expected flag means the host is running with different CPU-isolation / c-state / mitigations settings than the repo declares.',
        cmdline_drift, expected_cmdline, EXPECTED_CMDLINE,
    )
    out.extend(cmdline_lines)

    # 6. Repo-vs-fleet systemd timer drift
    expected_timers = load_expected_list(EXPECTED_TIMERS)
    timer_drift = compute_repo_list_drift(
        host_snapshots, host_groups, expected_timers,
        section_name='KTP SYSTEMD TIMERS'
    )
    timer_lines = render_repo_drift_section(
        'Repo-vs-fleet systemd timer drift',
        'Compares live `systemctl list-timers ktp-*` against `provision/expected-timers.conf`. If a host is missing a required KTP timer (e.g. `ktp-chrt.timer`), game-server pinning + SCHED_FIFO may silently stop being reapplied at 5-min intervals.',
        timer_drift, expected_timers, EXPECTED_TIMERS,
    )
    out.extend(timer_lines)

    # 7. Repo-vs-fleet /etc/rc.local drift (glob-pattern presence check)
    expected_rclocal = load_expected_list(EXPECTED_RC_LOCAL)
    rclocal_drift = compute_repo_glob_drift(
        host_snapshots, host_groups, expected_rclocal,
        section_name='/etc/rc.local (non-comment, sorted)'
    )
    rclocal_lines = render_repo_drift_section(
        'Repo-vs-fleet /etc/rc.local drift',
        'Compares live `/etc/rc.local` against `provision/expected-rc-local.conf` using glob patterns (so per-host NIC names and shell-style differences don\'t false-positive). Drift means the host is missing a KTP tuning line (CPU governor, THP, NIC offloads, conntrack NOTRACK, ring buffer, queue discipline, etc.).',
        rclocal_drift, expected_rclocal, EXPECTED_RC_LOCAL,
    )
    out.extend(rclocal_lines)

    # 8. HLTV recorder pairing, per instance against the derived mapping
    hltv_findings, hltv_unchecked = hltv or compute_hltv_pairing(HOSTS, host_snapshots)
    hltv_checked = sum(len(parse_hltv_pairing(s.get(HLTV_SECTION, []))[1])
                       for s in host_snapshots.values())
    out.extend(render_hltv_pairing_section(hltv_findings, hltv_unchecked, hltv_checked))

    repo_drift_by_category = {
        'sysctl': list(sysctl_drift),
        'binary': list(binary_drift),
        'cmdline': list(cmdline_drift),
        'timer': list(timer_drift),
        'rc.local': list(rclocal_drift),
        'hltv': list(hltv_findings),
    }
    return '\n'.join(out), bm_items, fleet_items, repo_drift_by_category


def drift_item_key(item, category):
    """Canonical string for a drift tuple (host, key, expected, actual) scoped
    by category (sysctl / binary / cmdline / timer / rc.local). Category prefix
    lets the Discord alert group drift by type for readability.

    State-file format change 2026-04-20: was `host|key|exp|actual`, now
    `category|host|key|exp|actual`. State files predating this change will
    see every drift item as "new" on first post-upgrade run — that's a one-
    time cost, acceptable for the readability win.
    """
    host, key, expected, actual = item
    return f'{category}|{host}|{key}|{expected}|{actual}'


def parse_drift_key(key):
    """Inverse of drift_item_key. Returns (category, host, key, expected, actual)."""
    parts = key.split('|', 4)
    if len(parts) != 5:
        return None
    return tuple(parts)


def load_state(path):
    if not path or not Path(path).exists():
        return set()
    try:
        data = json.loads(Path(path).read_text())
        return set(data.get('repo_drift', []))
    except Exception as e:
        print(f'WARN: could not load state file {path}: {e}', file=sys.stderr)
        return set()


def save_state(path, repo_drift_keys):
    if not path:
        return
    try:
        Path(path).write_text(json.dumps({
            'updated_at': datetime.now().isoformat(timespec='seconds'),
            'repo_drift': sorted(repo_drift_keys),
        }, indent=2))
    except Exception as e:
        print(f'WARN: could not save state file {path}: {e}', file=sys.stderr)


def carry_forward(previous_keys, failed_hosts, hltv_unjudged=()):
    """Previous drift keys belonging to hosts this run could not look at.

    A host that failed SSH reports nothing, so without these its standing items
    read as resolved, and return next week as new. The HLTV pairing can also skip
    a reachable host (a missing section, or an unmappable host before it), so its
    keys are kept for every host that check did not judge.
    """
    kept = set()
    for key in previous_keys:
        parsed = parse_drift_key(key)
        if not parsed:
            continue
        if parsed[1] in failed_hosts or (parsed[0] == 'hltv' and parsed[1] in hltv_unjudged):
            kept.add(key)
    return kept


def audit_exit_code(bm_count, repo_count, failed_hosts, unchecked=()):
    return ktp_exit_codes.verdict(found=bool(bm_count or repo_count),
                                  could_not_look=bool(failed_hosts or unchecked))


def post_discord(relay_url, auth_secret, channel_id, title, description, color=16763904):
    """Post an embed to the KTP Discord relay. Mirrors send_discord_embed from
    ktp-scheduled-restart.sh. Silent on failure (we don't want a broken relay
    to fail the audit run)."""
    payload = {
        'channelId': channel_id,
        'embeds': [{
            'title': title,
            'description': description[:4000],
            'color': color,
            'footer': {'text': f'ktp-audit @ {datetime.now().strftime("%m/%d/%Y %I:%M %p EST")}'},
        }],
    }
    try:
        req = urllib.request.Request(
            relay_url,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'X-Relay-Auth': auth_secret,
                'Content-Type': 'application/json',
            },
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
        return True
    except Exception as e:
        print(f'WARN: Discord post failed: {e}', file=sys.stderr)
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=str, help='Output path for markdown report (default: stdout)')
    parser.add_argument('--include-ignored', action='store_true',
                        help='Include per-host-expected-to-differ keys in the report')
    parser.add_argument('--state', type=str,
                        help='Path to state file persisting last-run repo-drift set. Enables diff-based alerting.')
    parser.add_argument('--alert-discord', action='store_true',
                        help='If drift changed vs --state file, POST the diff to the KTP Discord relay. '
                             'Uses env vars KTP_RELAY_URL, KTP_RELAY_SECRET, KTP_ALERT_CHANNEL.')
    args = parser.parse_args()

    if not SNAPSHOT_SCRIPT.exists():
        print(f'ERROR: snapshot script not found at {SNAPSHOT_SCRIPT}', file=sys.stderr)
        sys.exit(ktp_exit_codes.COULD_NOT_LOOK)

    print(f'Snapshotting {len(HOSTS)} hosts in parallel...', file=sys.stderr)
    host_snapshots = {}
    errors = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(HOSTS)) as ex:
        futures = {ex.submit(run_snapshot, h): h for h in HOSTS}
        for fut in concurrent.futures.as_completed(futures):
            name, text, err = fut.result()
            # A warning on stderr beside a full snapshot is not an unreached host;
            # dropping it would read its standing drift as resolved.
            if text.strip():
                host_snapshots[name] = parse_snapshot(text)
                print(f'  {name}: OK ({len(text)} chars)', file=sys.stderr)
                if err:
                    print(f'  {name}: stderr (snapshot kept): {err}', file=sys.stderr)
            else:
                errors[name] = err or 'snapshot printed nothing'
                print(f'  {name}: FAILED ({errors[name]})', file=sys.stderr)

    if not host_snapshots:
        print('ERROR: no successful snapshots', file=sys.stderr)
        sys.exit(ktp_exit_codes.COULD_NOT_LOOK)

    hltv_judged = set()
    hltv = compute_hltv_pairing(HOSTS, host_snapshots, judged=hltv_judged)
    report, bm_items, fleet_items, repo_by_category = render_report(
        host_snapshots, errors, include_ignored=args.include_ignored, hltv=hltv
    )

    if args.out:
        Path(args.out).write_text(report, encoding='utf-8')
        print(f'Report: {args.out}', file=sys.stderr)
    else:
        print(report)

    total_repo = sum(len(v) for v in repo_by_category.values())
    print(f'\nBaremetal drift items: {len(bm_items)}', file=sys.stderr)
    print(f'Fleet-wide drift items: {len(fleet_items)}', file=sys.stderr)
    # The gate's completion marker, and the only line that says a sweep was partial.
    print(f'hosts reached: {len(host_snapshots)}/{len(HOSTS)}', file=sys.stderr)
    print(f'Repo-vs-fleet drift items: {total_repo}', file=sys.stderr)
    for cat, items in repo_by_category.items():
        print(f'  {cat}: {len(items)}', file=sys.stderr)

    # State-file diff + Discord alert — keys are category-prefixed
    current_keys = set()
    for cat, items in repo_by_category.items():
        for item in items:
            current_keys.add(drift_item_key(item, cat))
    previous_keys = load_state(args.state) if args.state else set()
    current_keys |= carry_forward(previous_keys, set(errors),
                                  {h['name'] for h in HOSTS} - hltv_judged)
    new_keys = current_keys - previous_keys
    resolved_keys = previous_keys - current_keys

    if args.state and previous_keys:
        print(f'Repo-drift delta vs last run: +{len(new_keys)} new, -{len(resolved_keys)} resolved',
              file=sys.stderr)

    if args.alert_discord and (new_keys or resolved_keys):
        relay_url = os.environ.get('KTP_RELAY_URL')
        auth_secret = os.environ.get('KTP_RELAY_SECRET')
        channel_id = os.environ.get('KTP_ALERT_CHANNEL')
        if not (relay_url and auth_secret and channel_id):
            print('WARN: --alert-discord set but KTP_RELAY_URL/KTP_RELAY_SECRET/KTP_ALERT_CHANNEL not all in env — skipping',
                  file=sys.stderr)
        else:
            lines = [f'**+{len(new_keys)} new, -{len(resolved_keys)} resolved**', '']

            def render_group(label, keys):
                """Render one new-or-resolved group, nested by category."""
                if not keys:
                    return []
                out = [f'**{label}:**']
                by_cat = defaultdict(list)
                for k in keys:
                    parsed = parse_drift_key(k)
                    if parsed:
                        by_cat[parsed[0]].append(parsed)
                for cat in ('sysctl', 'binary', 'cmdline', 'timer', 'rc.local', 'hltv'):
                    if cat not in by_cat:
                        continue
                    out.append(f'__{cat}__ ({len(by_cat[cat])})')
                    for _, host, key, expected, actual in sorted(by_cat[cat]):
                        # Compact one-line format: host · key · exp → act
                        out.append(f'• `{host}` · `{key}` · `{expected}` → `{actual}`')
                    out.append('')
                return out

            if new_keys:
                lines.extend(render_group('⚠️ New drift', new_keys))
            if resolved_keys:
                lines.extend(render_group('✅ Resolved', resolved_keys))

            # KTP palette (ktp_alert_routing): red on new drift, green on pure-resolution
            color = 15548997 if new_keys else 5763719
            post_discord(
                relay_url, auth_secret, channel_id,
                title='<:KTP:1002382703020212245> KTP Fleet Drift Δ',
                description='\n'.join(lines),
                color=color,
            )

    if args.state:
        save_state(args.state, current_keys)

    if errors:
        print(f'AUDIT INCOMPLETE: {len(errors)} host(s) not snapshotted. '
              'This is not a clean result.', file=sys.stderr)
    for why in hltv[1]:
        print(f'AUDIT INCOMPLETE: HLTV pairing not checked: {why}', file=sys.stderr)
    sys.exit(audit_exit_code(len(bm_items), total_repo, errors, hltv[1]))


if __name__ == '__main__':
    ktp_exit_codes.run(main)
