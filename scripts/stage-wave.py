#!/usr/bin/env python3
"""stage-wave.py -- one command to stage a deploy wave with the safety gates the
manual process relies on but no tool enforced.

It wraps the proven `deploy-to-fleet.py` push (per-instance isolation + the
FS-01 coverage backstop) and adds the gates that made the ad-hoc wave staging
safe (it said "the two gates" while listing five; a count in prose has no test
holding it true):

  1. PRE-STAGE ATTRIBUTION GATE. Refuses to stage if ANY `.new` already exists
     in the fleet swap globs (serverfiles + ktpamx dlls/modules/plugins). The
     nightly 03:00 auto-swap is indiscriminate -- a leftover `.new` from another
     change would activate alongside yours and you'd be bisecting a live fleet
     in the morning. This is the "one wave per nightly, never stacked" rule made
     mechanical. Override with --allow-existing-new only for a deliberate stack.
     NOTE: this gate runs ONCE, before anything is staged -- a multi-artifact
     wave staged one -f at a time will trip it on the second call, which is a
     usage trap, not the gate misfiring. -f and --expect are both repeatable:
     pass every artifact's pair in ONE invocation (see Usage below) and the
     gate never sees a partial stage to object to.

  2. EXPECTED-MD5 ASSERTION. `--expect <basename>=<md5>` refuses to stage an
     artifact whose local md5 doesn't match what you reviewed. A plugin built by
     its OWN repo's compile.sh bakes a per-minute KTP_BUILD_TIME, so an accidental
     rebuild in a new minute silently changes the shipped md5 -- measured on
     KTPMatchHandler 526da23, two builds a minute apart differ by 72,498 bytes and
     by one byte of size. KTPAMXX's IN-TREE plugins (stats_logging, admin) bake no
     stamp and rebuild bit-for-bit, but --expect still earns its keep there,
     because a DIFFERENT amxxpc also changes the bytes and no commit pins the
     compiler. ("Verify by md5, not banner.")

  3. WAVE-TIME RUNNER GATE. `--expect-runner <basename>=<md5>` refuses to stage
     unless the Tier-2 runner already holds the matching KTP_TEST_MODE build.
     That is a different binary from the one being staged, so its md5 must be
     supplied: a version string cannot distinguish two builds of the same version,
     and identity is the md5. (The version IS readable out of a compiled `.amxx` --
     `scripts/amxx_version.py` and `build_stamp()` below both inflate the container.
     Only `strings` fails on it.) This answers a question the drift checker
     structurally cannot:
     it compares the runner against the FLEET, so on 2026-08-03 it saw a runner
     that was newer than the fleet by mtime and still two versions behind the
     artifact being waved. Staging a test-mode plugin without this flag warns.

  4. SINGLE-INSTANCE TARGETING. `--ports` narrows the wave to named instances --
     `--hosts denver --ports 27018` stages one instance and nothing else. The
     attribution gate, mode-match and md5 verify all scope to the SAME set, so a
     narrowed stage can neither be blocked by an unrelated `.new` elsewhere nor
     report "clean" on the strength of instances it never writes to. A port that
     is not an active instance is fatal, never silently dropped (Chicago has no
     27019). Output says NOT A FLEET WAVE so a soak cannot be misread as one.

  5. ROLLBACK PRESERVATION. `--pull-live DIR` downloads each artifact's LIVE
     counterpart from every target instance BEFORE staging, verifies the md5 of
     the copy that landed, and names it `<basename>.<host>-<port>.<md5>` so the
     file carries its own provenance. The fleet keeps no rollback copies and the
     swap is `mv -f`, so the running build is the only copy of itself that
     exists. Any failure -- including a live file that is ABSENT -- is fatal and
     nothing stages: "nothing to back up" and "the probe looked in the wrong
     place" must not be indistinguishable.

  6. ROW-FLIP GATE. Refuses to stage while an EARLIER wave has already activated
     and its version row still names the build it replaced. The
     bump checklist puts that flip after activation, so it depended on someone
     coming back the next morning -- on 2026-09-01 two rows were skipped out of
     one wave and nothing noticed for a day, with the table reading as
     authoritative the whole time. The intent is recorded here at stage time
     (see ktp-wave-ledger.py) and checked on the next stage, which is the action
     that was going to happen anyway; flipping the row clears the gate by
     itself. --allow-unreconciled overrides.

  7. BUILD-BASE RECORD. `--base <basename>=[owner/repo@]<sha>` records the
     source commit each artifact was compiled from, into the same wave ledger
     entry as its md5. REQUIRED by default: --allow-missing-base is the opt-out,
     and it says NOT RECORDED in the ledger rather than leaving the field blank.
     The md5 answers "is this the same file" and never "has this moved since",
     and the base is a fact only the person running this command holds -- this
     tool has no idea which repo the artifact came out of.
     Reproducibility is per ARTIFACT CLASS, and reading it as "none of them"
     discourages the one check that catches a bad build:
       - KTPAMXX's IN-TREE plugins (`plugins/dod/stats_logging.sma`,
         `plugins/admin.sma`) bake NEITHER a sha NOR a timestamp --
         `ktp_version_reporter.inc` defaults KTP_BUILD_SHA and KTP_BUILD_TIME to
         the literal "unknown" and no build script in that repo defines either --
         so a rebuild from the same commit IS byte-identical and rebuild-and-
         compare DOES find the base. The catch is the compiler, not the source:
         no commit pins `amxxpc`, so the answer is only as good as the binary
         you rebuild with.
       - A plugin built by its OWN repo's `compile.sh` bakes a per-minute
         KTP_BUILD_TIME, so rebuild-and-compare returns a MISMATCH for the
         CORRECT base unless the exact UTC minute is already known.
       - The C++ side (ReHLDS, modules) bakes a build-id and `__DATE__`, same
         outcome.
     Stage time is the last moment the base is known for the latter two, which is
     why this is a gate here and not a reminder in a checklist -- and recording it
     for the first class too is what keeps the reproducibility check cheap.

  8. ACTIVATION-DAY GATE. A staged `.new` swaps in at the next 03:00 ET, so the
     rule is judged by the day it ACTIVATES, not the day it is staged: fleet
     activations happen Monday-Saturday mornings, and a wave staged Saturday
     night would swap in on Sunday, the one league match day. Refuses when that
     activation lands on a Sunday. `--emergency "<reason>"` is the
     operator's named call for a fix to something broken in production right
     now; the reason is written into the wave ledger. Never an agent's judgment.

  9. NATIVE-RESOLUTION GATE (`.amxx` artifacts only). Refuses to stage a plugin
     that calls a native the FIELDED modules do not export. AMXX resolves a
     plugin's natives table at LOAD, not at call, so one missing name makes the
     whole plugin `ps_bad_load` -- it does not degrade, it does not run -- and
     nothing on the host reports it: the swap is `mv -f` and the post-swap script
     looks for leftover `.new` files, not load status. A runtime `if` in front of
     the call does not help, because the reference is in the table either way.
     This is the gate for the cross-component half of a wave: a plugin and a
     module from one commit are fine, a plugin from a newer commit than the
     fielded module is a fleet-wide outage of that plugin.
     A name the tokens and the live baseline miss is then looked up in the
     modules' native registration tables, which is what finds a core native
     whose string the linker tail-merged into a longer one (`strtolower` inside
     `mb_strtolower`).
     `--allow-native NAME` (repeatable) lets exactly that name through and
     records it in the wave ledger; any other unresolved native still refuses.
     `--allow-unresolved-natives` skips the gate, which is correct only when the
     module half is in the SAME wave: both activate at one restart, so the
     mid-state never runs. It is recorded in the ledger too.

 10. SWAP-WINDOW GATE. Refuses to stage (or unstage) between 02:50 and 03:15 ET.
     The nightly swap renames whatever `.new` it finds some tens of seconds after
     03:00, so a stage running across it can land on either side of the swap and
     the ledger's activation date is then wrong by a day. `--allow-swap-window`
     overrides.

 11. MODULE-DEPENDENCY GATE. Refuses to stage a plugin build listed in
     MODULE_DEPENDENCIES onto any instance that will not be running an approved
     build of the module it depends on after the swap (the live module, or the
     one staged in this same wave). The native gate cannot catch this: the
     natives resolve on the old module, the plugin loads, and then every call
     fails. KTPMatchHandler 0.10.192+ needs the 1.4.0 curl module, or every
     Discord and AC call fails with code 77 for a day. So does any plugin built
     against the `ktp_discord.inc` that verifies certificates, recognised by
     that include's TLS helper in the plugin's debug symbols; a plugin that
     calls curl and carries no debug symbols cannot be judged and is refused.
     The refusal names each instance. `--allow-module-mismatch "<reason>"` overrides; the reason is
     written into the wave ledger.
 12. DROPPED-NATIVE GATE (module `.so` artifacts in the AMXX tree). The reverse
     of gate 9: refuses to stage a module that no longer exports a native some
     LIVE plugin on a target instance calls, because that plugin goes
     ps_bad_load at the swap. It reads every target's plugins and modules, and
     reports plugin, native, outgoing module and instance. A plugin staged in
     the same wave is judged by its incoming build. `--allow-dropped-natives
     "<reason>"` overrides; the reason is written into the wave ledger.

Then it stages every artifact as `<name>.new` to all selected instances (each
upload lands under a name the swap globs cannot match and is renamed only once
its md5 checks), mode-matches each `.new` to the live file it will replace (so
the post-swap permissions are correct), writes each instance's staged manifest
(`serverfiles/.ktp-staged.md5`, which the nightly swap checks every `.new`
against), and prints the exact morning-after verification command.

A stage that fails on some instances removes the `.new` files it did land --
only files whose md5 is this wave's -- and verifies they are gone, so 03:00 has
nothing of a failed stage to activate. When a removal cannot be confirmed, or
the stage ran with `--allow-existing-new` (whose stack it must not unpick), it
records a PARTIAL wave in the ledger instead, saying how many instances will
activate, and exits non-zero.

`--unstage WAVE_ID --reason "..."` removes exactly that wave's `.new` files
(matched by md5), verifies they are gone on every instance, then records the
wave as cancelled in the ledger.

It NEVER restarts a server. `.new` files activate at the next 03:00 ET nightly
swap (`ktp-scheduled-restart.sh`). Reuses `deploy-to-fleet.py`'s SERVERS
topology and password-from-env, so there is one source of truth for the fleet
list and no secret/IP is duplicated here.

Usage:
  # a plugin wave (basename=md5 pins each artifact to its reviewed build;
  #                basename=sha records what it was BUILT FROM)
  stage-wave.py -f compiled/KTPMatchHandler.amxx --expect KTPMatchHandler.amxx=0d3a174eb96e638579125a8f1a4cd23c \
                                                 --base   KTPMatchHandler.amxx=afraznein/KTPMatchHandler@b891b0e \
                -f compiled/ktp_cvar.amxx        --expect ktp_cvar.amxx=6e55811b716a03e294941ab03ddd85c1 \
                                                 --base   ktp_cvar.amxx=afraznein/KTPCvarChecker@27223fa
  # a module wave
  stage-wave.py -f dodx_ktp_i386.so --expect dodx_ktp_i386.so=<md5>
  # a single-instance soak, preserving the live build first
  stage-wave.py --hosts denver --ports 27018 --pull-live local/rollback/soak-20260824 \
                -f dodx_ktp_i386.so --expect dodx_ktp_i386.so=<md5>
  # just check attribution is clean, stage nothing
  stage-wave.py --preflight-only
  # take a staged wave back off the fleet before its swap
  stage-wave.py --unstage 20261201T221500Z --reason "regression found in review"
  # run every read-only gate, stage nothing (it does connect, to read the fleet)
  stage-wave.py -f foo.amxx --dry-run
  # a plugin wave gated on the runner holding the matching TEST-mode build
  stage-wave.py -f compiled/KTPMatchHandler.amxx \
                --expect        KTPMatchHandler.amxx=<production md5> \
                --expect-runner KTPMatchHandler.amxx=<TEST-mode md5>

Env: KTP_FLEET_SSH_KEY (a per-person key, no fallback), else KTP_FLEET_SSH_PASSWORD
     (or ~/.ktp_fleet_ssh_password), same as deploy-to-fleet.py.
     Run through ktp-deploy.py on the data server: shared ledger, rows, lock and
     rollback dir (docs/runbooks/SHARED_STAGE_WAVE.md).
     KTP_TIER2_SSH_HOST / _USER / _PASSWORD / KTP_TIER2_TREE for --expect-runner.
     No default host: an --expect-runner that cannot reach the runner is FATAL,
     never skipped -- an unverifiable gate is not a passed gate.
     KTP_CLAUDE_MD / KTP_WAVE_LEDGER_DIR for the row-flip gate (ktp-wave-ledger.py).
"""

import argparse
import fnmatch
import hashlib
import importlib.util
import os
import posixpath
import re
import struct
import subprocess
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import NamedTuple, Optional
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402

try:
    import paramiko
except ImportError:
    print("ERROR: paramiko not installed. Run: pip install paramiko")
    sys.exit(1)

# Import the sibling deploy-to-fleet.py (hyphens => load by path). We reuse its
# SERVERS (the 24-instance topology), the FS-01-hardened push, and the
# password helper -- so this tool holds no IPs, no creds, and no fleet list of
# its own to drift.
_HERE = os.path.dirname(os.path.abspath(__file__))


# Every sibling this file loads, so the freshness guard checks all of them.
_LOADED = []


def _load_sibling(mod_name, filename):
    _LOADED.append(filename)
    spec = importlib.util.spec_from_file_location(mod_name, os.path.join(_HERE, filename))
    mod = importlib.util.module_from_spec(spec)
    # Registered before exec: dataclasses resolve annotations through
    # sys.modules, and a module missing from it raises during class creation.
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


d2f = _load_sibling("deploy_to_fleet", "deploy-to-fleet.py")
ledger = _load_sibling("ktp_wave_ledger", "ktp-wave-ledger.py")
natgate = _load_sibling("ktp_check_plugin_natives", "ktp-check-plugin-natives.py")
amxxver = _load_sibling("amxx_version", "amxx_version.py")

# A wave stager that is itself behind origin/main stages happily and skips, in
# silence, every gate it has never heard of. Checks the siblings too: a fresh
# stage-wave.py on top of a stale deploy-to-fleet.py is the same defect.
freshness = _load_sibling("ktp_script_freshness", "ktp_script_freshness.py")

# The four swap globs the nightly restart script activates (explicit, not
# recursive -- mirrors ktp-scheduled-restart.sh). Any .new here activates.
SWAP_GLOBS = [
    "serverfiles/*.new",
    "serverfiles/dod/addons/ktpamx/dlls/*.new",
    "serverfiles/dod/addons/ktpamx/modules/*.new",
    "serverfiles/dod/addons/ktpamx/plugins/*.new",
]

# The nightly swap refuses a `.new` whose md5 disagrees with this file. One per
# instance, in serverfiles/, as `md5  <path relative to serverfiles>` lines.
MANIFEST = ".ktp-staged.md5"

# Local ET wall-clock bounds of the window around the 03:00 swap.
SWAP_WINDOW_ET = ((2, 50), (3, 15))

_REMOTE_DONE = "__KTP_STAGE_DONE__"


def in_swap_window(now=None):
    """True between SWAP_WINDOW_ET's bounds, ET, when a stage can race the swap."""
    local = ledger.et_local(time.time() if now is None else now)
    hm = (local.hour, local.minute)
    return SWAP_WINDOW_ET[0] <= hm < SWAP_WINDOW_ET[1]


def manifest_rel(remote_dir, basename):
    """The swap target's path relative to serverfiles/, as the manifest names it."""
    rel = remote_dir[len("serverfiles"):].strip("/") if remote_dir.startswith("serverfiles") \
        else remote_dir.strip("/")
    return f"{rel}/{basename}" if rel else basename


def _run_per_host(plan, build_cmd):
    """Run build_cmd(user, port_items) once per host in `plan`, in parallel.

    Returns {hk: output text, or None} and {hk: error}. An output without the
    completion token is an error: a truncated read must not look like an answer.
    """
    outs, errs = {}, {}

    def one(hk):
        info = d2f.SERVERS[hk]
        try:
            ssh = _connect(info)
            try:
                _, so, _ = ssh.exec_command(build_cmd(info["user"], plan[hk]), timeout=120)
                text = so.read().decode("utf-8", "replace")
            finally:
                ssh.close()
        except Exception as e:
            return hk, None, repr(e)
        if _REMOTE_DONE not in text:
            return hk, None, "output truncated (no completion token)"
        return hk, text, None

    if not plan:
        return outs, errs
    with ThreadPoolExecutor(max_workers=len(plan)) as pool:
        for hk, text, err in pool.map(one, list(plan)):
            outs[hk] = text
            if err:
                errs[hk] = err
    return outs, errs


def _removal_command(user, port_items):
    parts = []
    for p, items in sorted(port_items.items()):
        man = f"/home/{user}/dod-{p}/serverfiles/{MANIFEST}"
        for base, rdir, want in items:
            f = f"/home/{user}/dod-{p}/{rdir}/{base}.new"
            rel = manifest_rel(rdir, base)
            parts.append(
                f"f='{f}'; "
                f"if [ -f \"$f\" ] && [ \"$(md5sum < \"$f\" | cut -d' ' -f1)\" = '{want}' ]; then "
                f"rm -f \"$f\"; "
                f"if [ -f '{man}' ]; then awk -v r='{rel}' '$2 != r' '{man}' > '{man}.tmp' "
                f"&& mv -f '{man}.tmp' '{man}'; fi; fi; "
                f"if [ -f \"$f\" ]; then echo \"@@ {p} {base} PRESENT $(md5sum < \"$f\" | cut -d' ' -f1)\"; "
                f"else echo '@@ {p} {base} GONE'; fi")
    parts.append(f"echo {_REMOTE_DONE}")
    return "; ".join(parts)


def remove_staged(plan):
    """Remove this wave's `.new` files, by md5, and say what is left.

    `plan` is {hk: {port: [(basename, remote_dir, md5), ...]}}. Only a `.new`
    whose md5 is the one given is removed, so a file someone else staged under
    the same name stays. Returns ({(hk, port, basename): state}, {hk: error}):

      removed      no `.new` of that name is there now
      present      ours, still there: the removal failed
      foreign      a `.new` of that name with another md5, left alone
      unconfirmed  the host could not be read, so nothing is known
    """
    outs, errs = _run_per_host(plan, _removal_command)
    states = {}
    for hk, ports in plan.items():
        seen = {}
        for ln in (outs.get(hk) or "").splitlines():
            bits = ln.split()
            if len(bits) >= 4 and bits[0] == "@@":
                seen[(int(bits[1]), bits[2])] = bits[3:]
        for p, items in ports.items():
            for base, _rdir, want in items:
                got = seen.get((p, base))
                if hk in errs or got is None:
                    states[(hk, p, base)] = "unconfirmed"
                elif got[0] == "GONE":
                    states[(hk, p, base)] = "removed"
                elif len(got) > 1 and got[1] == want:
                    states[(hk, p, base)] = "present"
                else:
                    states[(hk, p, base)] = "foreign"
    return states, errs


def _manifest_command(user, port_items):
    parts = []
    for p, items in sorted(port_items.items()):
        sf = f"/home/{user}/dod-{p}/serverfiles"
        man = f"{sf}/{MANIFEST}"
        rels = [manifest_rel(rdir, base) for base, rdir, _ in items]
        lines = " ".join(f"'{md5}  {rel}'" for (_, _, md5), rel in zip(items, rels))
        drop = " ".join(rels)
        # Keep another wave's line only while its .new is still there to be checked.
        parts.append(
            f"{{ if [ -f '{man}' ]; then while read -r h r; do "
            f"case ' {drop} ' in *\" $r \"*) continue ;; esac; "
            f"[ -n \"$r\" ] && [ -f \"{sf}/$r.new\" ] && printf '%s  %s\\n' \"$h\" \"$r\"; "
            f"done < '{man}'; fi; printf '%s\\n' {lines}; }} > '{man}.tmp' "
            f"&& mv -f '{man}.tmp' '{man}' && echo '@@ {p} OK'")
    parts.append(f"echo {_REMOTE_DONE}")
    return "; ".join(parts)


def write_manifests(host_keys, artifacts, port_filter=None):
    """Record (md5, path) for each staged `.new` in its instance's manifest.

    Another wave's line is kept while its `.new` is still staged, so a deliberate
    stack keeps both; a spent line (its file already swapped) is dropped, so it
    cannot refuse a later file of the same name. Returns ([(hk, port)] not written, {hk: error}); an instance without
    its line swaps unchecked at 03:00, as before this existed, and the swap logs it.
    """
    plan = {hk: {p: [(a.basename, a.remote_dir, a.md5) for a in artifacts]
                 for p in _ports_for(hk, port_filter)} for hk in host_keys}
    outs, errs = _run_per_host(plan, _manifest_command)
    unwritten = []
    for hk, ports in plan.items():
        text = outs.get(hk) or ""
        for p in ports:
            if f"@@ {p} OK" not in text:
                unwritten.append((hk, p))
    return unwritten, errs


# KTP_BUILD_TIME as compile.sh writes it: `date -u +%Y-%m-%dT%H:%MZ`.
STAMP_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ")


def build_stamp(path):
    """KTP_BUILD_TIME baked into a compiled .amxx, or None.

    The one value that makes a STAMPED artifact rebuildable, and the one that
    cannot be recovered after the fact: a `.amxx` built by its own repo's
    `compile.sh` is not reproducible across minutes, so an artifact whose stamp
    went unrecorded cannot be rebuilt to its own md5 even from the exact commit.
    Read it while the file is in hand.

    None here is not a defect. KTPAMXX's in-tree plugins define no stamp at all
    (`ktp_version_reporter.inc` falls back to the literal "unknown"), so None
    means "this class is byte-reproducible from its commit", not "the stamp was
    lost" -- against the same `amxxpc`, which no commit pins.

    `strings` finds nothing here -- the AMX image is zlib-compressed inside the
    AMXX container, and Pawn stores a string one character per 32-bit cell. So:
    inflate each plugin section, then take the low byte of every cell.
    """
    try:
        b = open(path, "rb").read()
        magic, _ver, n = struct.unpack_from("<IHB", b, 0)
        if magic != 0x414D5858:
            return None
        off = 7
        for _ in range(n):
            _cell, _image, disksize, _mem, offs = struct.unpack_from("<BIIII", b, off)
            off += 17
            raw = zlib.decompress(b[offs:offs + disksize])
            text = "".join(chr(c) if 32 <= c < 127 else "\0" for c in raw[0::4])
            m = STAMP_RE.search(text)
            if m:
                return m.group()
    except Exception:
        return None
    return None


def activation_day(now=None):
    """(epoch, weekday name) of the 03:00 ET swap a stage made at `now` activates on."""
    now = time.time() if now is None else now
    epoch = ledger.next_activation(now)
    return epoch, ledger.et_local(epoch).strftime("%A")


def match_day_activation(now=None):
    """The weekday name when the next swap lands on league match day, else None.

    Sunday only. Saturday is NOT a match day (operator, 2026-10-09), so a Friday-night
    stage activating Saturday 03:00 is ordinary and must not need --emergency. Naming
    this `weekend_*` was the bug: it read as both weekend days and enforced both.
    """
    _, day = activation_day(now)
    return day if day == "Sunday" else None


def parse_base_pins(values):
    """{basename: base} from repeatable `--base BASENAME=BASE`. Raises ValueError.

    Validated against the ledger's own BASE_RE so the shape this tool accepts and
    the shape the record will hold can never drift apart.
    """
    out = {}
    for v in values:
        if "=" not in v:
            raise ValueError(f"--base must be BASENAME=BASE, got '{v}'")
        k, b = v.split("=", 1)
        k, b = k.strip(), b.strip()
        if not ledger.BASE_RE.match(b):
            raise ValueError(f"--base {k}: '{b}' is not a build base. Want "
                             f"[owner/repo@]<7-40 hex>[-dirty], e.g. "
                             f"{k}=afraznein/KTPMatchHandler@b891b0e")
        out[k] = b
    return out


def detect_build_base(local_path):
    """Best-effort `owner/repo@sha[-dirty]` for the tree an artifact sits in, or None.

    SUGGESTED IN AN ERROR MESSAGE ONLY -- never recorded on its own. HEAD is what
    the repo says now, and an artifact is just a file: it can predate the
    checkout it sits beside (KTPMatchHandler 0.10.170 was built four hours after
    HEAD moved, and the reverse ordering leaves no trace), or have been copied
    into a staging tree that is not a repo at all. A guessed base reads exactly
    like a supplied one, so guessing quietly is worse than not recording.
    """
    d = os.path.dirname(os.path.abspath(local_path))

    def git(*a):
        return subprocess.run(("git", "-C", d) + a, capture_output=True, text=True, timeout=15)

    try:
        head = git("rev-parse", "--short=12", "HEAD")
        if head.returncode != 0 or not head.stdout.strip():
            return None
        sha = head.stdout.strip()
        dirty = "-dirty" if git("status", "--porcelain").stdout.strip() else ""
        url = git("config", "--get", "remote.origin.url").stdout.strip()
        m = re.search(r"[:/]([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?$", url)
        slug = f"{m.group(1)}/{m.group(2)}@" if m else ""
        cand = f"{slug}{sha}{dirty}"
        return cand if ledger.BASE_RE.match(cand) else None
    except Exception:
        return None


def _connect(host_info):
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(pinned_host_key_policy())
    ssh.connect(host_info["host"], username=host_info["user"], timeout=30,
                **d2f.fleet_ssh_auth())
    return ssh


def _ports_for(hk, port_filter=None):
    """ACTIVE ports on a host, narrowed by --ports. CHI has no 27019."""
    ports = d2f.SERVERS[hk].get("ports", d2f.PORTS)
    if port_filter is None:
        return list(ports)
    return [p for p in ports if p in port_filter]


def refuse_stray(flag, keyed, artifacts):
    """A key naming no artifact in this wave is a typo, and a typo leaves the artifact unpinned."""
    stray = sorted(set(keyed) - {a.basename for a in artifacts})
    if stray:
        sys.exit(f"FATAL: {flag} names artifacts not in this wave: {', '.join(stray)} "
                 f"(staging: {', '.join(sorted(a.basename for a in artifacts))}). (Nothing staged.)")


def _target_instances(host_keys, port_filter=None):
    """(host_key, port) for every selected ACTIVE instance."""
    return [(hk, p) for hk in host_keys for p in _ports_for(hk, port_filter)]


_ATTR_DONE = "__KTP_ATTR_DONE__"


def attribution_command(ports):
    """List each instance's staged .new files, with a marker proving its tree was listed."""
    parts = []
    for p in ports:
        globs = " ".join(f"~/dod-{p}/{g}" for g in SWAP_GLOBS)
        parts.append(f"if ls ~/dod-{p}/serverfiles >/dev/null 2>&1; then "
                     f"ls -d {globs} 2>/dev/null; echo '@@LISTED {p}'; fi")
    parts.append(f"echo {_ATTR_DONE}")
    return "; ".join(parts)


def parse_attribution(ports, text):
    """(found .new paths, error or None). A tree that was not listed is an error, never clean."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if _ATTR_DONE not in lines:
        return None, "listing truncated (no completion marker) -- not treated as clean"
    listed = {ln[len("@@LISTED "):] for ln in lines if ln.startswith("@@LISTED ")}
    unlisted = [p for p in ports if str(p) not in listed]
    if unlisted:
        return None, ("could not list " + ", ".join(f"dod-{p}/serverfiles" for p in unlisted)
                      + " -- not treated as clean")
    return [ln for ln in lines if not ln.startswith("@@") and ln != _ATTR_DONE], None


def preflight_attribution(host_keys, port_filter=None):
    """Return {(*host*): [existing .new paths]} across the swap globs. Empty = clean.

    Scoped to the SELECTED instances. A soak stage to one instance must not be
    blocked by an unrelated `.new` on an instance it is not touching -- and,
    more importantly, must not report "clean" on the strength of instances it
    never intends to write to.
    """
    def scan(hk):
        info = d2f.SERVERS[hk]
        ports = _ports_for(hk, port_filter)
        try:
            ssh = _connect(info)
            _, so, _ = ssh.exec_command(attribution_command(ports), timeout=40)
            found, err = parse_attribution(ports, so.read().decode(errors="replace"))
            ssh.close()
            return hk, found, err
        except Exception as e:
            return hk, None, repr(e)

    out = {}
    with ThreadPoolExecutor(max_workers=len(host_keys)) as pool:
        for hk, found, err in pool.map(scan, host_keys):
            out[hk] = {"found": found, "err": err}
    return out


# Plugins the Tier-2 runner holds as KTP_TEST_MODE builds. Staging one of these
# to the fleet without the runner holding the matching test build means the next
# suite run certifies a build nobody is about to ship. Mirrors PLUGINS_TESTMODE
# in ktp-tier2-stack-drift.py -- keep the two in step.
# KTPHudObserver is externally maintained -- never staged or waved from here.
RUNNER_TESTMODE_PLUGINS = {
    "KTPMatchHandler.amxx",
    "KTPPracticeMode.amxx",
    "KTPScoreTracker.amxx",
    "KTPAdminAudit.amxx",
}

# Runner location. No default host: this tool deliberately holds no IPs, and a
# gate that silently skips when unconfigured is worse than no gate, so an
# --expect-runner with no host configured is fatal rather than skipped.
RUNNER_HOST = os.environ.get("KTP_TIER2_SSH_HOST", "")
RUNNER_USER = os.environ.get("KTP_TIER2_SSH_USER", "root")
RUNNER_TREE = os.environ.get("KTP_TIER2_TREE", "/opt/ktp-tier2-runner/serverfiles")
RUNNER_PLUGIN_DIR = "dod/addons/ktpamx/plugins"


def runner_md5s(basenames):
    """{basename: md5-or-None} for the runner's copy of each plugin. Raises on connect failure."""
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(pinned_host_key_policy())
    pw = os.environ.get("KTP_TIER2_SSH_PASSWORD") or None
    ssh.connect(RUNNER_HOST, username=RUNNER_USER, password=pw, timeout=30)
    try:
        paths = " ".join(f"'{RUNNER_TREE}/{RUNNER_PLUGIN_DIR}/{b}'" for b in basenames)
        _, so, _ = ssh.exec_command(f"md5sum {paths} 2>/dev/null", timeout=60)
        got = {}
        for ln in so.read().decode().splitlines():
            parts = ln.split()
            if len(parts) == 2:
                got[os.path.basename(parts[1])] = parts[0].lower()
        return {b: got.get(b) for b in basenames}
    finally:
        ssh.close()


def mode_match(host_keys, artifacts, port_filter=None):
    """chmod each staged .new to match the live file it will replace (else 644)."""
    def fix(hk):
        info = d2f.SERVERS[hk]
        ports = _ports_for(hk, port_filter)
        cmds = []
        for p in ports:
            for a in artifacts:
                base = f"/home/{info['user']}/dod-{p}/{a.remote_dir}/{a.basename}"
                cmds.append(f"( [ -f '{base}' ] && chmod --reference='{base}' '{base}.new' "
                            f"|| chmod 644 '{base}.new' ) && echo '@@MODE {p} {a.basename}'")
        cmds.append(f"echo {_ATTR_DONE}")
        try:
            ssh = _connect(info)
            out = ssh.exec_command(" ; ".join(cmds), timeout=60)[1].read().decode(errors="replace")
            ssh.close()
        except Exception as e:
            return hk, repr(e)
        lines = {ln.strip() for ln in out.splitlines()}
        if _ATTR_DONE not in lines:
            return hk, "chmod output truncated (no completion marker)"
        failed = [f"{p}:{a.basename}" for p in ports for a in artifacts
                  if f"@@MODE {p} {a.basename}" not in lines]
        return hk, (f"chmod did not complete for {', '.join(failed)}" if failed else None)

    errs = {}
    with ThreadPoolExecutor(max_workers=len(host_keys)) as pool:
        for hk, err in pool.map(fix, host_keys):
            if err:
                errs[hk] = err
    return errs


def native_resolution(host_keys, artifacts, port_filter=None):
    """Which natives each `.amxx` artifact needs that its target cannot supply.

    AMXX resolves a plugin's natives table at LOAD. One unresolved name and the
    plugin is `ps_bad_load` -- the whole plugin, not the one call -- and the host
    says nothing, because the swap is `mv -f` and the post-swap script checks for
    leftover `.new` files rather than load status.

    The baseline is the LIVE artifact of the same basename, not a name list: it
    is loading right now, so every native IT references is resolvable here by
    demonstration. That matters because AMXX's CORE natives are not all
    recoverable from a `.so` string table (`copy` and `log_message` are not), so
    a bare "is this name in the module" test reports false positives on a plugin
    that has run for weeks. What this returns is the natives the INCOMING build
    adds and the instance cannot supply -- the only set that can turn a working
    plugin into a dead one.

    The baseline does not cover a core native the incoming build is the first to
    call (`strtolower`, which the linker tail-merged into `mb_strtolower`). So a
    name still missing after the tokens and the baseline is checked against the
    instance's modules' AMX_NATIVE_INFO tables before it is reported: a name
    counts only where a {name, function} entry registers it exactly.

    Returns (findings, errors), findings as (hk, port, basename, [names]). An
    instance that cannot be read, or whose live counterpart is absent, is an
    ERROR -- never a pass. A gate that cannot see is not a gate that agrees.
    """
    plugins = [a for a in artifacts if a.basename.endswith(".amxx")]
    if not plugins:
        return [], []
    broken = [(a.basename, amxx_unreadable(a.local_path)) for a in plugins]
    broken = [(b, why) for b, why in broken if why]
    if broken:
        return [], [(None, None, b, f"local artifact not readable ({why})") for b, why in broken]
    need = {a.basename: set(natgate.required_natives(a.local_path)) for a in plugins}
    unreadable = [b for b, n in need.items() if not n]
    if unreadable:
        return [], [(None, None, b, "no natives table read out of the local artifact")
                    for b in unreadable]

    findings, errors = [], []
    so_cache = {}  # module md5 -> registered native names, shared across hosts

    def worker(hk):
        info = d2f.SERVERS[hk]
        found, errs = [], []
        try:
            ssh = _connect(info)
            sftp = ssh.open_sftp()
        except Exception as e:
            return [], [(hk, None, None, f"connect: {e!r}")]
        home = f"/home/{info['user']}"
        try:
            for p in _ports_for(hk, port_filter):
                inst = f"dod-{p}"

                def run(cmd, _s=ssh):
                    _, so, _ = _s.exec_command(cmd, timeout=120)
                    return so.read().decode("utf-8", "replace")

                provided, socount = natgate.provided_natives(run, inst)
                if socount < 1 or len(provided) < natgate.PROVIDER_FLOOR:
                    errs.append((hk, p, None,
                                 f"provider set {len(provided)} tokens from {socount} .so "
                                 "-- probe untrustworthy, not a finding"))
                    continue
                residual = {}
                for a in plugins:
                    baseline = natgate._fetch_natives(sftp, home, inst, a.basename)
                    if not baseline:
                        errs.append((hk, p, a.basename,
                                     "no live counterpart to baseline against "
                                     "-- probe untrustworthy, not a finding"))
                        continue
                    missing = need[a.basename] - provided - baseline
                    if missing:
                        residual[a.basename] = missing
                if not residual:
                    continue
                # Only now read the modules' registration tables: a tail-merged
                # name is in no token, but the table still points at it.
                registered, why = natgate.instance_registered_natives(run, sftp, home, inst, so_cache)
                if why:
                    errs.append((hk, p, None, f"registered-natives read: {why} "
                                 "-- probe untrustworthy, not a finding"))
                    continue
                for name, missing in residual.items():
                    if missing - registered:
                        found.append((hk, p, name, sorted(missing - registered)))
        finally:
            sftp.close()
            ssh.close()
        return found, errs

    with ThreadPoolExecutor(max_workers=len(host_keys)) as ex:
        for f, e in ex.map(worker, host_keys):
            findings.extend(f)
            errors.extend(e)
    return findings, errors


class ModuleDependency(NamedTuple):
    plugin: str                 # a basename, or an fnmatch pattern such as "*.amxx"
    min_version: Optional[str]  # applies from this plugin version up
    module: str
    allowed_md5: frozenset
    why: str
    debug_symbol: Optional[str] = None  # applies to any build carrying this function


# KTPAMXXCurl builds that ship the CA bundle fallback, 1.4.0 onwards.
CURL_1_4_MD5 = frozenset({
    "cdbb655bd66d58075eedca627ceffd01",  # 1.4.0
    "2d6bae678c22db65660645b6d7f57a69",  # 1.4.1
    "ea35613d9341606d5a0189ed24993eac",  # 1.4.2
})

# A plugin build that only works on top of a specific module build. The native
# gate cannot see these: the natives resolve on the old module, and the plugin
# loads and then fails every call. Add a reviewed re-cut's md5 to allowed_md5.
MODULE_DEPENDENCIES = (
    ModuleDependency(
        plugin="KTPMatchHandler.amxx", min_version="0.10.192",
        module="amxxcurl_ktp_i386.so",
        allowed_md5=CURL_1_4_MD5,
        why="it turns TLS verification on, and an older curl module fails every "
            "Discord and AC call it makes with code 77"),
    # The consumers' own versions say nothing about which include they were
    # built with, so the include's TLS helper is the marker. Any plugin, so a
    # new consumer is covered without a row here.
    ModuleDependency(
        plugin="*.amxx", min_version=None,
        module="amxxcurl_ktp_i386.so",
        allowed_md5=CURL_1_4_MD5,
        why="it was built against the ktp_discord.inc that verifies the relay's "
            "certificate, and an older curl module fails every Discord call with code 77",
        debug_symbol="ktp_discord_curl_tls"),
)

AMX_FLAG_DEBUG = 0x02
AMX_DBG_MAGIC = 0xF1EF
CURL_NATIVE_PREFIX = "curl_"


def _debug_symbols(image):
    """Symbol names in one AMX image's debug block, or None if it carries none.

    Pawn appends the debug block at the header's `size`; its symbol records are
    address(4) tag(2) codestart(4) codeend(4) ident(1) vclass(1) dim(2) name\0
    then dim * (tag(2) size(4)). Parsed, not grepped, so a symbol that merely
    ends with the wanted name is not a match.
    """
    try:
        size, = struct.unpack_from("<i", image, 0)
        flags, = struct.unpack_from("<H", image, 8)
        if not flags & AMX_FLAG_DEBUG:
            return None
        (_dsize, magic, _fv, _av, _fl, files, lines, symbols,
         _tags, _autos, _states) = struct.unpack_from("<iHBBhhhhhhh", image, size)
        if magic != AMX_DBG_MAGIC:
            return None
        off = size + 22
        for _ in range(files):
            off = image.index(b"\0", off + 4) + 1
        off += 8 * lines
        names = set()
        for _ in range(symbols):
            dim, = struct.unpack_from("<h", image, off + 16)
            end = image.index(b"\0", off + 18)
            names.add(image[off + 18:end].decode("latin-1"))
            off = end + 1 + 6 * dim
        return names
    except (struct.error, ValueError):
        return None


def debug_symbols(path):
    """Every debug symbol name in a compiled plugin, or None if any image lacks a readable block."""
    images = amxxver.inflate(path)
    if not images:
        return None
    names = set()
    for image in images:
        got = _debug_symbols(image)
        if got is None:
            return None
        names |= got
    return names


def amxx_unreadable(path):
    """Why a compiled plugin cannot be read whole, or None when every section its header declares inflates.

    `amxxver.inflate` skips a section that will not decompress and returns [] for a
    file that is not a container at all, so a gate reading its output sees a broken
    build as one with no symbols and no natives -- which every gate here passes.
    """
    with open(path, "rb") as fh:
        head = fh.read(7)
    if len(head) < 7 or struct.unpack_from("<I", head, 0)[0] != amxxver.AMXX_MAGIC:
        return "not an AMXX container"
    declared, got = head[6], len(amxxver.inflate(path))
    if declared == 0 or got < declared:
        return f"{got} of {declared} declared sections decompress"
    return None


def _dep_matches(dep, basename):
    return fnmatch.fnmatchcase(basename, dep.plugin)


def _dep_applies(dep, artifact):
    """(applies, error): whether this build is bound by `dep`, or why that cannot be decided."""
    try:
        return _dep_applies_unguarded(dep, artifact)
    except OSError as e:
        return False, f"local artifact not readable ({e.strerror or e}), so whether it needs {dep.module} cannot be decided"


def _dep_applies_unguarded(dep, artifact):
    broken = amxx_unreadable(artifact.local_path)
    if broken:
        return False, (f"local artifact not readable ({broken}), so whether it needs "
                       f"{dep.module} cannot be decided")
    if dep.min_version is not None:
        got = version_tuple(amxxver.extract_for_basename(artifact.local_path, artifact.basename))
        if got is None:
            return False, ("version not readable out of the local artifact, so "
                           f"whether it needs {dep.module} cannot be decided")
        if got >= version_tuple(dep.min_version):
            return True, None
    if dep.debug_symbol is not None:
        names = debug_symbols(artifact.local_path)
        if names is not None:
            return dep.debug_symbol in names, None
        # No symbols to read. Only a plugin that never calls curl is safe to pass.
        if any(n.startswith(CURL_NATIVE_PREFIX) for n in natgate.required_natives(artifact.local_path)):
            return False, (f"no readable debug symbols, so whether it was built with "
                           f"{dep.debug_symbol} (and needs {dep.module}) cannot be decided")
    return False, None


def dependency_trigger(dep):
    """How a refusal names what bound the plugin."""
    if dep.min_version is not None:
        return f"{dep.plugin} {dep.min_version}+"
    return f"a plugin built with {dep.debug_symbol}"

_VERSION_PREFIX_RE = re.compile(r"\d+(?:\.\d+)*")


def version_tuple(text):
    """(0, 10, 192) from '0.10.192' (a trailing suffix is ignored), or None."""
    m = _VERSION_PREFIX_RE.match(text or "")
    return tuple(int(x) for x in m.group().split(".")) if m else None


def _module_md5_command(user, port_items):
    parts = []
    for p, items in sorted(port_items.items()):
        for base, rdir in items:
            f = f"/home/{user}/dod-{p}/{rdir}/{base}"
            parts.append(f"if [ -f '{f}' ]; then echo \"@@ {p} {base} $(md5sum < '{f}' | cut -d' ' -f1)\"; "
                         f"else echo '@@ {p} {base} ABSENT'; fi")
    parts.append(f"echo {_REMOTE_DONE}")
    return "; ".join(parts)


def module_dependencies(host_keys, artifacts, port_filter=None, deps=None):
    """Which target instances would run a plugin on a module build it cannot work with.

    The module each instance will run after the swap is the incoming one when it
    is in this wave (both activate at one restart), else the live one. Returns
    (findings, errors): findings as (hk, port, plugin, module, md5-or-ABSENT, dep),
    errors as (hk, port, name, message). An unreadable version or instance is an
    error, never a pass. Findings carry the ModuleDependency that bound them as a
    sixth field.
    """
    deps = MODULE_DEPENDENCIES if deps is None else deps
    incoming = {a.basename: a.md5 for a in artifacts}
    active, errors = [], []
    for a in artifacts:
        for dep in deps:
            if not _dep_matches(dep, a.basename):
                continue
            applies, why_not = _dep_applies(dep, a)
            if why_not:
                errors.append((None, None, a.basename, why_not))
            elif applies:
                active.append((a.basename, dep))
    if errors or not active:
        return [], errors

    targets = _target_instances(host_keys, port_filter)
    md5s = {}
    to_read = sorted({d.module for _, d in active if d.module not in incoming})
    if to_read:
        plan = {}
        for hk, p in targets:
            plan.setdefault(hk, {})[p] = [(m, d2f.route_for(m)) for m in to_read]
        outs, errs = _run_per_host(plan, _module_md5_command)
        for hk, err in errs.items():
            errors.append((hk, None, None, err))
        for hk, text in outs.items():
            for ln in (text or "").splitlines():
                bits = ln.split()
                if len(bits) == 4 and bits[0] == "@@":
                    md5s[(hk, int(bits[1]), bits[2])] = bits[3]
    findings = []
    for plugin, dep in active:
        for hk, p in targets:
            have = incoming.get(dep.module) or md5s.get((hk, p, dep.module))
            if have is None:
                if hk not in {e[0] for e in errors} and (hk, p, dep.module) not in {e[:3] for e in errors}:
                    errors.append((hk, p, dep.module, "live md5 not read"))
            elif have not in dep.allowed_md5:
                findings.append((hk, p, plugin, dep.module, have, dep))
    return findings, errors


KTPAMX_ROOT = "serverfiles/dod/addons/ktpamx"


def _wave_modules(artifacts):
    """{path under ktpamx/: artifact} for every `.so` this wave stages into the AMXX tree."""
    out = {}
    for a in artifacts:
        rdir = a.remote_dir.strip("/")
        if a.basename.endswith(".so") and (rdir == KTPAMX_ROOT or rdir.startswith(KTPAMX_ROOT + "/")):
            out[posixpath.join(rdir[len(KTPAMX_ROOT):].lstrip("/"), a.basename)] = a
    return out


def _ktpamx_listing_command(user, ports):
    parts = []
    for p in sorted(ports):
        base = f"/home/{user}/dod-{p}/{KTPAMX_ROOT}"
        parts.append(f"echo '@@PORT {p}'; if [ -d '{base}' ]; then ( cd '{base}' && "
                     "find . -type f \\( -name '*.so' -o -name '*.amxx' \\) -exec md5sum {} + ); "
                     "else echo '@@NOINST'; fi")
    parts.append(f"echo {_REMOTE_DONE}")
    return "; ".join(parts)


def _parse_ktpamx_listing(text):
    """{port: {path under ktpamx/: md5}}, or None for an instance with no ktpamx tree."""
    out, port = {}, None
    for ln in (text or "").splitlines():
        if ln.startswith("@@PORT "):
            port = int(ln.split()[1])
            out[port] = {}
        elif ln == "@@NOINST" and port is not None:
            out[port] = None
        elif port is not None and out.get(port) is not None:
            bits = ln.split(None, 1)
            if len(bits) == 2 and re.fullmatch(r"[0-9a-f]{32}", bits[0]):
                rel = bits[1].strip()
                out[port][rel[2:] if rel.startswith("./") else rel] = bits[0]
    return out


def dropped_natives(host_keys, artifacts, port_filter=None):
    """Which LIVE plugins call a native that an incoming module no longer exports.

    The native-resolution gate reads the plugin side of a wave. This is the other
    side: a module wave can drop or rename a native, and every plugin that calls
    it goes ps_bad_load at the swap with nothing on the host to say so.

    Read per target instance, not from a pinned plugin set: what loads is what is
    on that instance, and instances legitimately differ. A plugin staged in this
    same wave is judged by its incoming build. The native names a module offers
    are the identifier tokens in its `.so` plus the names its AMX_NATIVE_INFO
    tables register, as the plugin gate reads them -- the tables are what still
    name a native whose string was tail-merged into a longer one, so dropping
    one of those is seen too. Only a native that some OUTGOING module offered and
    nothing on the instance offers after the swap is reported.

    Every distinct file is read once (cached by md5) and parsed here in memory, so
    the before and after token sets come from one tokenizer and nothing is written
    to this machine.

    Returns (findings, errors): findings as (hk, port, plugin, [(native, module)]),
    errors as (hk, port, name, message). An instance that cannot be read, has no
    plugins, or yields an empty natives table is an ERROR, never a pass.
    """
    wave_mods = _wave_modules(artifacts)
    if not wave_mods:
        return [], []
    errors = []
    incoming_tokens = {}
    for rel, a in wave_mods.items():
        incoming_tokens[rel] = (natgate.module_tokens(a.local_path)
                                | natgate.registered_natives(a.local_path))
        if not incoming_tokens[rel]:
            errors.append((None, None, a.basename, "no identifier tokens read out of the local module"))
    incoming_plugins = {}
    for a in artifacts:
        if a.basename.endswith(".amxx"):
            broken = amxx_unreadable(a.local_path)
            if broken:
                errors.append((None, None, a.basename, f"local artifact not readable ({broken})"))
                continue
            incoming_plugins[a.basename] = set(natgate.required_natives(a.local_path))
            if not incoming_plugins[a.basename]:
                errors.append((None, None, a.basename, "no natives table read out of the local artifact"))
    if errors:
        return [], errors

    targets = _target_instances(host_keys, port_filter)
    plan = {}
    for hk, p in targets:
        plan.setdefault(hk, []).append(p)
    outs, errs = _run_per_host(plan, _ktpamx_listing_command)
    for hk, err in errs.items():
        errors.append((hk, None, None, f"ktpamx listing: {err}"))
    listings = {}
    for hk, text in outs.items():
        if text is None:
            continue
        for p, files in _parse_ktpamx_listing(text).items():
            listings[(hk, p)] = files

    def is_plugin(rel):
        return rel.startswith("plugins/") and rel.endswith(".amxx") and rel.count("/") == 1

    want = {}  # md5 -> (hk, remote path), first holder wins
    for (hk, p), files in listings.items():
        for rel, md5 in (files or {}).items():
            if rel.endswith(".so") or is_plugin(rel):
                want.setdefault(md5, (hk, f"/home/{d2f.SERVERS[hk]['user']}/dod-{p}/{KTPAMX_ROOT}/{rel}"))

    tokens, natives = {}, {}

    def fetch(hk):
        got, bad = {}, []
        mine = [(m, path) for m, (h, path) in want.items() if h == hk]
        if not mine:
            return got, bad
        try:
            ssh = _connect(d2f.SERVERS[hk])
        except Exception as e:
            return got, [(hk, None, None, f"connect: {e!r}")]
        try:
            sftp = ssh.open_sftp()
            try:
                for m, path in mine:
                    try:
                        blob = natgate.remote_bytes(sftp, path)
                    except Exception as e:
                        bad.append((hk, None, posixpath.basename(path), f"read: {e!r}"))
                        continue
                    if hashlib.md5(blob).hexdigest() != m:
                        bad.append((None, None, m, "file read does not match its listed md5"))
                        continue
                    got[m] = (natgate.tokens_in(blob) | natgate.registered_in(blob),
                              set(natgate.natives_in(blob)))
            finally:
                sftp.close()
        finally:
            ssh.close()
        return got, bad

    holders = sorted({h for h, _ in want.values()})
    if holders:
        with ThreadPoolExecutor(max_workers=len(holders)) as ex:
            for got, bad in ex.map(fetch, holders):
                errors.extend(bad)
                for m, (toks, needs) in got.items():
                    tokens[m], natives[m] = toks, needs

    findings = []
    for hk, p in targets:
        if (hk, p) not in listings:
            if hk not in errs:
                errors.append((hk, p, None, "no ktpamx listing returned"))
            continue
        files = listings[(hk, p)]
        if files is None:
            errors.append((hk, p, None, "no ktpamx tree on this instance"))
            continue
        offered_by = {}
        for rel in wave_mods:
            m = files.get(rel)
            if m is None:
                continue  # a module new to this instance takes nothing away
            if m not in tokens:
                errors.append((hk, p, posixpath.basename(rel), "live module not read"))
                continue
            for t in tokens[m]:
                offered_by.setdefault(t, []).append(posixpath.basename(rel))
        after = set().union(*incoming_tokens.values())
        for rel, m in files.items():
            if rel.endswith(".so") and rel not in wave_mods:
                if m not in tokens:
                    errors.append((hk, p, posixpath.basename(rel), "live module not read"))
                    continue
                after |= tokens[m]
        dropped = set(offered_by) - after
        plugins = sorted(rel for rel in files if is_plugin(rel))
        if not plugins:
            errors.append((hk, p, None, "no live plugins listed -- probe untrustworthy, not a pass"))
            continue
        for rel in plugins:
            name = posixpath.basename(rel)
            need = incoming_plugins.get(name)
            if need is None:
                need = natives.get(files[rel])
                if not need:
                    errors.append((hk, p, name, "no natives table read out of the live plugin"))
                    continue
            hit = sorted(need & dropped)
            if hit:
                findings.append((hk, p, name, [(n, "/".join(sorted(offered_by[n]))) for n in hit]))
    return findings, errors


def pull_live(host_keys, artifacts, dest, port_filter=None):
    """Download the LIVE counterpart of every artifact from every target instance.

    The fleet keeps no rollback copies and the nightly swap is `mv -f`, so the
    running build is the only copy of itself that exists anywhere. Staging over
    it without pulling it first makes the change one-way.

    Saved as `<basename>.<host>-<port>.<md5>` so the filename carries its own
    provenance -- a rollback copy whose identity rests on a sidecar note is one
    lost note away from being unusable.

    Also reads each outgoing artifact's baked KTP_BUILD_TIME, which is the only
    moment it is cheap: the file is already local and md5-verified. Without it a
    lost copy is unrebuildable, because the stamp feeds back in as
    KTP_BUILD_TIME_OVERRIDE. Returned as a 6th tuple field, None for artifacts
    that bake no stamp (modules, the engine, a pre-override build).

    Returns (saved, errors). An instance whose live file is ABSENT is recorded
    as an error, not skipped: "there was nothing to back up" and "the probe
    looked in the wrong place" are indistinguishable from a silent skip.
    """
    os.makedirs(dest, exist_ok=True)
    saved, errors = [], []

    def worker(hk):
        info = d2f.SERVERS[hk]
        got, errs = [], []
        try:
            ssh = _connect(info)
            sftp = ssh.open_sftp()
        except Exception as e:
            return [], [(hk, None, None, f"connect: {e!r}")]
        for p in _ports_for(hk, port_filter):
            for a in artifacts:
                remote = f"/home/{info['user']}/dod-{p}/{a.remote_dir}/{a.basename}"
                try:
                    _, so, _ = ssh.exec_command(f"md5sum '{remote}'", timeout=30)
                    out = so.read().decode().split()
                    if not out:
                        errs.append((hk, p, a.basename, "live file ABSENT (nothing to roll back to)"))
                        continue
                    md5 = out[0]
                    local = os.path.join(dest, f"{a.basename}.{hk}-{p}.{md5}")
                    sftp.get(remote, local)
                    # Verify the copy that landed, not the one we asked for.
                    import hashlib
                    h = hashlib.md5()
                    with open(local, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
                    if h.hexdigest() != md5:
                        errs.append((hk, p, a.basename, f"md5 mismatch after download: {h.hexdigest()} != {md5}"))
                        continue
                    got.append((hk, p, a.basename, md5, local, build_stamp(local)))
                except Exception as e:
                    errs.append((hk, p, a.basename, repr(e)))
        sftp.close()
        ssh.close()
        return got, errs

    with ThreadPoolExecutor(max_workers=max(1, len(host_keys))) as pool:
        for got, errs in pool.map(worker, host_keys):
            saved.extend(got)
            errors.extend(errs)
    return saved, errors


def stage(host_keys, artifacts, parallel, port_filter=None):
    """Reuse deploy-to-fleet's push + coverage backstop. Returns (outcomes, missing)."""
    targets = _target_instances(host_keys, port_filter)
    outcomes = []
    stop = threading.Event()

    def host_worker(hk):
        info = d2f.SERVERS[hk]
        res = []
        for p in [pp for h, pp in targets if h == hk]:
            if stop.is_set():
                for a in artifacts:
                    res.append(d2f.Outcome(hk, p, a.basename, "interrupted",
                                           "stopped by Ctrl-C before this instance"))
                continue
            try:
                res.extend(d2f.deploy_to_instance(hk, info, p, artifacts, dry_run=False))
            except Exception as e:
                for a in artifacts:
                    res.append(d2f.Outcome(hk, p, a.basename, "deploy_error", str(e)[:80]))
        return res

    # A pool's exit waits for every worker, so Ctrl-C alone would let the whole stage finish
    # and then skip the unwind; the flag stops each host after the instance in progress.
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futs = {pool.submit(host_worker, hk): hk for hk in host_keys}
        pending = set(futs)
        while pending:
            try:
                for fut in as_completed(pending):
                    pending.discard(fut)
                    hk = futs[fut]
                    try:
                        outcomes.extend(fut.result())
                    except Exception as e:
                        for _hk, p in targets:
                            if _hk == hk:
                                for a in artifacts:
                                    outcomes.append(d2f.Outcome(hk, p, a.basename, "worker_crash",
                                                                str(e)[:80]))
            except KeyboardInterrupt:
                if not stop.is_set():
                    print("\nInterrupted: finishing the instance in progress on each host. If that "
                          "leaves the wave incomplete, what it landed is taken back.",
                          file=sys.stderr)
                stop.set()
    if stop.is_set() and not any(o.status in d2f.FAIL_STATUSES for o in outcomes):
        print("\nThe interrupt came too late to stop anything: the WHOLE wave is staged and "
              "stays staged. Use --unstage to take it back.", file=sys.stderr)

    missing = d2f.print_summary(outcomes, artifacts, dry_run=False, expected_instances=targets)
    return outcomes, missing


def _print_removal(states, errs):
    for hk, err in sorted(errs.items()):
        print(f"  [{hk}] could not read: {err}", file=sys.stderr)
    for (hk, p, base), st in sorted(states.items()):
        if st != "removed":
            print(f"  [{hk}:{p}] {base}.new: {st.upper()}", file=sys.stderr)


NEVER_RENAMED = ("ssh_fail", "sftp_fail", "md5_mismatch")


def unwind_failed_stage(outcomes, artifacts, keep, targets):
    """After a stage that failed somewhere, take back what it landed.

    Returns the (hk, port, basename) that will still activate at 03:00. `keep`
    (the stage ran with --allow-existing-new) leaves everything in place: a
    deliberate stack may hold a `.new` this wave did not write but cannot tell
    apart, so it is not this tool's to remove.
    """
    status = {(hk, p, a.basename): None for hk, p in targets for a in artifacts}
    status.update({(o.host_key, o.port, o.artifact): o.status for o in outcomes})
    # Only these prove no `.new` was written: the upload or its md5 check failed
    # before the rename. Any other outcome -- including a reply lost after the
    # rename -- may have left one.
    never_renamed = {k for k, st in status.items() if st in NEVER_RENAMED}
    if keep:
        return sorted(k for k in status if k not in never_renamed)
    by_name = {a.basename: a for a in artifacts}
    plan = {}
    for hk, p, b in status:
        a = by_name[b]
        plan.setdefault(hk, {}).setdefault(p, []).append((b, a.remote_dir, a.md5))
    print(f"\nRemoving any .new of this wave from all {len(status)} target(s), matched by md5...")
    states, errs = remove_staged(plan)
    _print_removal(states, errs)
    foreign = sorted(k for k, st in states.items() if st == "foreign")
    if foreign:
        print(f"  WARNING: a .new with another md5 sits at {len(foreign)} target(s) and will swap "
              f"at 03:00 regardless: {', '.join(f'{hk}:{p} {b}' for hk, p, b in foreign)}",
              file=sys.stderr)
    # A foreign .new where this stage's own rename ended in rename_fail is this stage's
    # wrong bytes that the upload could not discard.
    return sorted(k for k, st in states.items()
                  if st == "present"
                  or (st == "unconfirmed" and k not in never_renamed)
                  or (st == "foreign" and status.get(k) == "rename_fail"))


def unstage(wave_id, reason):
    """Remove a recorded wave's `.new` files, verify, then cancel it in the ledger.

    Exit codes: 0 unstaged and cancelled, or already cancelled; 1 a file would
    not go, the wave was reconciled or the fleet shows it already (partly)
    activated, or a same-named `.new` with another md5 will still swap tonight;
    2 could not look (no such
    wave, a host unread, or a host the fleet list no longer knows).
    """
    waves = {e["wave_id"]: (p, e) for p, e in ledger.load_waves(include_reconciled=True)}
    got = waves.get(wave_id)
    if got is None:
        print(f"No wave {wave_id} in {ledger.ledger_dir()}. Known: "
              f"{', '.join(sorted(waves)) or '(none)'}", file=sys.stderr)
        return 2
    path, entry = got
    if entry.get("cancelled_at"):
        print(f"wave {wave_id} is already cancelled ({entry.get('cancelled_reason')}); "
              "nothing to do.")
        return 0
    if entry.get("reconciled_at"):
        print(f"wave {wave_id} was reconciled -- it shipped, so there is nothing to unstage.",
              file=sys.stderr)
        return 1
    if entry.get("soak_verified_at"):
        print(f"wave {wave_id} was soak verified -- it activated on its targets, so there is "
              "nothing of it to unstage. A staged .new of the same md5 belongs to its promotion "
              "wave; unstage that one by its own id.", file=sys.stderr)
        return 1
    arts =[(a["basename"], a.get("remote_dir") or "", a["md5"]) for a in entry["artifacts"]]
    unrouted = [b for b, d, _ in arts if not d]
    if unrouted:
        print(f"wave {wave_id} records no remote dir for {', '.join(unrouted)}, so its "
              ".new cannot be located. Nothing removed.", file=sys.stderr)
        return 2
    unknown = sorted(h for h in entry["hosts"] if h not in d2f.SERVERS)
    if unknown:
        print(f"wave {wave_id} names host(s) the fleet list does not know: {', '.join(unknown)}. "
              "Their instances cannot be checked, so nothing is removed or recorded.",
              file=sys.stderr)
        return 2
    hosts = list(entry["hosts"])
    plan = {hk: {p: list(arts) for p in _ports_for(hk)
                 if ledger.in_scope(entry, f"{hk}:{p}")} for hk in hosts}

    # Before anything is removed: a wave that already swapped is not ours to unpick, and
    # the same md5 staged by a later wave would otherwise be deleted on the way to refusing.
    read = ledger.fleet_read(ledger.sweep_basenames([(path, entry)]), hosts=hosts)
    if read.errors:
        ledger._print_read_errors(read)
        print("The fleet could not be read, so nothing is removed or recorded.", file=sys.stderr)
        return 2
    pre = ledger.cancel_check(entry, ledger.FleetRead(live=read.live))
    if not pre.ok:
        for ln in pre.lines:
            print(ln, file=sys.stderr)
        print("Nothing removed.", file=sys.stderr)
        return 1

    print(f"Unstaging wave {wave_id} from {sum(len(v) for v in plan.values())} instance(s):")
    for b, _d, m in arts:
        print(f"  {b}  {m}")
    states, errs = remove_staged(plan)
    _print_removal(states, errs)
    removed = sum(1 for st in states.values() if st == "removed")
    if errs or any(st == "unconfirmed" for st in states.values()):
        print("Could not confirm the removal on every instance. Nothing recorded.", file=sys.stderr)
        return 2
    if any(st == "present" for st in states.values()):
        print("A .new of this wave is still staged. Nothing recorded.", file=sys.stderr)
        return 1
    print(f"  no .new of this wave remains ({removed} instance-artifact pair(s) checked).")

    read = ledger.fleet_read(ledger.sweep_basenames([(path, entry)]), hosts=hosts)
    if read.errors:
        ledger._print_read_errors(read)
        print("The fleet could not be re-read, so the cancel is not recorded.", file=sys.stderr)
        return 2
    chk = ledger.cancel_check(entry, read)
    for ln in chk.lines:
        print(ln, file=sys.stdout if chk.ok else sys.stderr)
    if not chk.ok:
        return 1
    ledger.mark_cancelled(path, entry, reason, "stage-wave --unstage")
    print(f"\nRecorded: wave {wave_id} CANCELLED -- {reason}")
    foreign = sorted(k for k, st in states.items() if st == "foreign")
    if foreign:
        print(f"\nBUT a .new of the same name with another md5 is staged at {len(foreign)} "
              f"target(s) and WILL swap at 03:00: "
              f"{', '.join(f'{hk}:{p} {b}' for hk, p, b in foreign)}", file=sys.stderr)
        return 1
    return 0


# Printed through the wrapper because a bare ktp-verify-deploy.py on a workstation
# has neither credential and refuses (exit 4), so the copy-pasteable command has to
# be the one that reaches the rcon leg. --include-engine always: an out-of-band
# engine push is exactly what a plugin wave's sign-off would otherwise not look at.
SIGNOFF_WRAPPER = "python scripts/run-fleet-script.py"


def success_banner(unpinned, attribution_skipped, mode_failed, manifest_missing):
    """Only what actually ran: the stage can succeed with a gate skipped."""
    parts = ["md5-verified against --expect" if not unpinned else
             f"md5-verified against the local file only ({', '.join(unpinned)} not pinned)"]
    parts.append("attribution gate SKIPPED (--allow-existing-new)" if attribution_skipped
                 else "attribution clean")
    if mode_failed:
        parts.append("mode-match INCOMPLETE")
    if manifest_missing:
        parts.append("staged manifest INCOMPLETE")
    return ", ".join(parts) + "."


def hand_record_command(artifacts, bases, host_keys, targets, narrowed) -> str:
    """The `record` line to run when the ledger write failed; a narrowed stage keeps its targets,
    or reconcile would judge it across every instance of its hosts."""
    pairs = " ".join(f"-a {a.basename}={a.md5}:{a.remote_dir}" for a in artifacts)
    base_args = " ".join(f"--base {n}={b}" for n, b in sorted(bases.items()))
    cmd = (f"ktp-wave-ledger.py record {pairs} {base_args} --hosts {','.join(host_keys)} "
           f"--targets {len(targets)}")
    if narrowed:
        cmd += f" --instances {','.join(f'{hk}:{p}' for hk, p in targets)}"
    return cmd


def morning_after_commands() -> list:
    return [
        f"  {SIGNOFF_WRAPPER} ktp-verify-deploy.py --scope all --include-engine --check-runtime",
        "    <- every instance against the reference, on disk AND loaded (rcon).",
        f"  {SIGNOFF_WRAPPER} ktp-wave-ledger.py reconcile",
        "    <- re-reads the fleet, then FAILS if the version row still disagrees.",
        "    Not optional in practice: until that row agrees, the next stage-wave is blocked.",
        "  From a worktree, set KTP_HOSTS_DIR to the project root first.",
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-f", "--file", action="append", default=[], dest="files",
                    help="Local artifact path. Repeatable.")
    ap.add_argument("--expect", action="append", default=[], metavar="BASENAME=MD5",
                    help="Pin an artifact's local md5 to its reviewed build. Repeatable.")
    ap.add_argument("--base", action="append", default=[], metavar="BASENAME=BASE",
                    help="The source commit this artifact was BUILT FROM, e.g. "
                         "KTPMatchHandler.amxx=afraznein/KTPMatchHandler@b891b0e. Repeatable, "
                         "and REQUIRED -- see --allow-missing-base. Written into the wave ledger "
                         "beside the md5. For a stamped `.amxx` and for the C++ side it cannot be "
                         "recovered afterwards; KTPAMXX's in-tree plugins ARE byte-reproducible "
                         "from their commit, against the same amxxpc.")
    ap.add_argument("--allow-missing-base", action="store_true",
                    help="Stage without recording a build base. The ledger then says NOT "
                         "RECORDED for that artifact -- permanently for a stamped `.amxx` or the "
                         "C++ side, since rebuilding candidate commits and comparing md5s cannot "
                         "find those. A KTPAMXX in-tree plugin can still be found that way.")
    ap.add_argument("--allow-unresolved-natives", action="store_true",
                    help="Skip the native-resolution gate. Correct when the MODULE half is in the "
                         "SAME wave -- both activate at one restart, so the mid-state never runs -- "
                         "and wrong otherwise: the plugin goes ps_bad_load on every instance at "
                         "once and nothing on the host says so.")
    ap.add_argument("--allow-native", metavar="NAME", action="append", default=[],
                    help="Let this one native through the native-resolution gate. Repeatable; "
                         "every other unresolved native still refuses. Written into the wave "
                         "ledger. Use it for a native you have shown the fielded build provides "
                         "and the gate cannot see, or for the module half of the same wave.")
    ap.add_argument("--allow-module-mismatch", metavar="REASON",
                    help="Stage a plugin build onto instances whose module is not the build it "
                         "depends on (see MODULE_DEPENDENCIES). Needs a reason, which is written "
                         "into the wave ledger. The plugin's calls through that module will fail "
                         "on those instances until the module follows.")
    ap.add_argument("--allow-dropped-natives", metavar="REASON",
                    help="Stage a module that no longer exports a native a live plugin on a target "
                         "calls. Needs a reason, which is written into the wave ledger. That plugin "
                         "will not load on those instances after the swap.")
    ap.add_argument("--hosts", default="all",
                    help=f'Comma-separated (or "all"). Choices: {",".join(d2f.SERVERS)}')
    ap.add_argument("--ports", default="all",
                    help='Comma-separated instance ports, or "all". Narrows the wave to specific '
                         'instances -- e.g. --hosts denver --ports 27018 for a single-instance soak. '
                         'The attribution gate, mode-match and md5 verify all scope to the same set.')
    ap.add_argument("--pull-live", metavar="DIR",
                    help="Before staging, download each artifact's LIVE counterpart from every target "
                         "instance into DIR. The fleet keeps no rollback copies and the swap is `mv -f`, "
                         "so the running build is the only copy that exists. Any download failure is "
                         "FATAL and nothing is staged.")
    ap.add_argument("--allow-existing-new", action="store_true",
                    help="Skip the attribution gate (deliberate stacked activation only). For a "
                         "multi-artifact wave staged one -f at a time, this is the WRONG fix -- pass "
                         "every -f/--expect pair in ONE invocation instead; the gate never blocks that.")
    ap.add_argument("--expect-runner", action="append", default=[], metavar="BASENAME=MD5",
                    help="Assert the Tier-2 runner holds this md5 (the TEST-mode build, which is a "
                         "different binary from the one being staged). Repeatable.")
    ap.add_argument("--no-runner-check", action="store_true",
                    help="Silence the missing --expect-runner warning (you have decided the runner "
                         "does not need to match this wave).")
    ap.add_argument("--row-version", action="append", default=[], metavar="BASENAME=VERSION",
                    help="The version this artifact's version row should read after activation. "
                         "Recorded in the wave ledger and quoted back if the row goes stale. "
                         "Repeatable; optional (the md5 is the identity either way).")
    ap.add_argument("--allow-unreconciled", action="store_true",
                    help="Skip the row-flip gate (a previous wave activated and its version row "
                         "is still stale). Fix the row instead -- that clears the gate by itself.")
    ap.add_argument("--emergency", metavar="REASON",
                    help="Operator's named call to stage a wave whose swap lands on a Sunday, "
                         "the league match day (a fix for something broken in production right "
                         "now). The reason "
                         "is recorded in the wave ledger. Not for an agent to invoke on its own.")
    ap.add_argument("--allow-swap-window", action="store_true",
                    help="Stage or unstage between 02:50 and 03:15 ET, where the run can race the "
                         "nightly swap and the ledger's activation date can be a day wrong.")
    ap.add_argument("--unstage", metavar="WAVE_ID",
                    help="Remove that recorded wave's .new files (matched by md5) from every "
                         "instance, verify they are gone, then record the wave as cancelled. "
                         "Needs --reason. Takes no -f.")
    ap.add_argument("--reason", help="Why the wave is being unstaged (with --unstage). Stored "
                                     "on the ledger entry.")
    ap.add_argument("--preflight-only", action="store_true", help="Run the attribution gate and exit.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Read-only check: connect, run every gate that reads the fleet, print what "
                         "would stage, and stop. Nothing is written to the fleet or the wave ledger "
                         "and no build is saved here. --expect-runner and --pull-live are not run.")
    ap.add_argument("--parallel", type=int, default=5)
    args = ap.parse_args()
    freshness.require_current(
        __file__, also=[*_LOADED, "ktp_hostkeys.py", "ktp_fleet_topology.py"],
        purpose="stage a wave to all 24 instances")

    live_run = not (args.dry_run or args.preflight_only)

    def refuse_in_swap_window():
        if in_swap_window() and not args.allow_swap_window:
            sys.exit("FATAL: inside the 02:50-03:15 ET window around the nightly swap. A stage "
                     "running across it can land on either side of the swap. Wait, or pass "
                     "--allow-swap-window. (Nothing staged.)")

    if live_run or args.unstage:
        refuse_in_swap_window()

    if args.unstage:
        if args.files:
            sys.exit("FATAL: --unstage takes no -f; it removes what the ledger recorded.")
        if not (args.reason or "").strip():
            sys.exit('FATAL: --unstage needs --reason "why"; it is stored on the cancelled wave.')
        sys.exit(unstage(args.unstage, args.reason.strip()))

    host_keys = list(d2f.SERVERS) if args.hosts == "all" else [h.strip() for h in args.hosts.split(",")]
    for hk in host_keys:
        if hk not in d2f.SERVERS:
            sys.exit(f"FATAL: unknown host '{hk}' (choices: {','.join(d2f.SERVERS)})")

    port_filter = None
    if args.ports != "all":
        try:
            port_filter = {int(p.strip()) for p in args.ports.split(",") if p.strip()}
        except ValueError:
            sys.exit(f"FATAL: --ports must be integers or 'all', got '{args.ports}'")
        selected = _target_instances(host_keys, port_filter)
        if not selected:
            sys.exit(f"FATAL: --ports {args.ports} selects ZERO active instances on "
                     f"{','.join(host_keys)}. Nothing staged.")
        # A filter that silently drops a port the operator asked for is the same
        # class of defect as a wave that silently stages fewer than 24.
        unmatched = sorted(port_filter - {p for _, p in selected})
        if unmatched:
            sys.exit(f"FATAL: --ports names {unmatched}, which is not an active instance on "
                     f"{','.join(host_keys)}. Nothing staged.")

    # ---- Activation-day gate (before anything touches the fleet) ----
    if not args.preflight_only:
        day = match_day_activation()
        if args.emergency is not None and not args.emergency.strip():
            sys.exit("FATAL: --emergency needs a reason. (Nothing staged.)")
        if day and not args.emergency:
            sys.exit(f"FATAL: the next 03:00 ET swap is a {day}, the league match day. Fleet "
                     "activations happen Monday-Saturday mornings: stage Sunday-Friday "
                     "evening. An emergency patch needs the operator's named call, then "
                     '--emergency "<reason>". (Nothing staged.)')
        if day:
            print(f"WARNING: --emergency: activating on a {day}: {args.emergency}")
            print()

    # ---- Row-flip gate (before anything touches the fleet) ----
    # The bump checklist's row flip runs AFTER activation, so it depends on
    # someone returning the next morning; on 2026-09-01 two rows were skipped in
    # one wave and nothing noticed for a day. Sitting the gate on the next stage
    # is what removes the dependency on remembering: the wave you are about to
    # push cannot go out until the last one's row agrees, and flipping the row
    # clears it with no second command to run.
    if not args.allow_unreconciled:
        gate = ledger.gate(auto_clear=not args.dry_run)
        stream = sys.stderr if gate.status != "clear" else sys.stdout
        for ln in gate.lines:
            print(ln, file=stream)
        if gate.status == "inconclusive":
            sys.exit("FATAL: cannot verify the previous wave's row flip. (Nothing staged.)")
        if gate.status == "blocked":
            for ln in ledger.format_block(gate):
                print(ln, file=sys.stderr)
            sys.exit("Aborting -- nothing staged.")
        print()

    # ---- Attribution gate (always runs; the whole point of the tool) ----
    if not args.allow_existing_new:
        print("Preflight: checking fleet for existing .new (clean-attribution gate)...")
        pf = preflight_attribution(host_keys, port_filter)
        dirty, errored = [], []
        for hk, r in pf.items():
            if r["err"]:
                errored.append((hk, r["err"]))
            elif r["found"]:
                dirty.append((hk, r["found"]))
        if errored:
            for hk, e in errored:
                print(f"  [{hk}] PREFLIGHT ERROR: {e}", file=sys.stderr)
            sys.exit("FATAL: could not verify attribution on every host -- aborting (nothing staged).")
        if dirty:
            print("FATAL: existing .new on the fleet -- staging now would stack activations:", file=sys.stderr)
            for hk, files in dirty:
                for f in files:
                    print(f"  [{hk}] {f}", file=sys.stderr)
            print("If these are earlier artifacts of THIS SAME wave (staged one -f at a time), that is", file=sys.stderr)
            print("the trap, not a second wave: -f and --expect are both repeatable, so re-run with every", file=sys.stderr)
            print("artifact's -f/--expect pair TOGETHER in one invocation -- the gate runs once, before", file=sys.stderr)
            print("anything is staged, so a single call for the whole wave never blocks itself. See the", file=sys.stderr)
            print("multi-artifact example in this script's own --help.", file=sys.stderr)
            sys.exit("Otherwise clear these by hand, or pass --allow-existing-new for a genuinely deliberate stack, and re-run.")
        print(f"  clean -- zero .new across {len(host_keys)} host(s). Attribution safe.\n")
    else:
        print("Preflight: SKIPPED (--allow-existing-new).\n")

    if args.preflight_only:
        print("Preflight-only: done."); return

    if not args.files:
        sys.exit("FATAL: no artifacts given (-f). Use --preflight-only to just check attribution.")

    # ---- Build + md5-pin ----
    artifacts = d2f.build_artifacts(args.files, override_remote=None)
    expect = {}
    for e in args.expect:
        if "=" not in e:
            sys.exit(f"FATAL: --expect must be BASENAME=MD5, got '{e}'")
        k, v = e.split("=", 1)
        expect[k.strip()] = v.strip().lower()
    refuse_stray("--expect", expect, artifacts)
    mismatches = [(a.basename, a.md5, expect[a.basename])
                  for a in artifacts if a.basename in expect and a.md5 != expect[a.basename]]
    if mismatches:
        print("FATAL: local md5 does not match --expect (accidental rebuild?):", file=sys.stderr)
        for name, got, want in mismatches:
            print(f"  {name}: got {got}  expected {want}", file=sys.stderr)
        sys.exit("Aborting (nothing staged). Rebuild churns md5 -- ship the reviewed artifact.")
    row_versions = {}
    for e in args.row_version:
        if "=" not in e:
            sys.exit(f"FATAL: --row-version must be BASENAME=VERSION, got '{e}'")
        k, v = e.split("=", 1)
        row_versions[k.strip()] = v.strip()
    refuse_stray("--row-version", row_versions, artifacts)
    unpinned = [a.basename for a in artifacts if a.basename not in expect]
    if unpinned:
        print(f"WARNING: not md5-pinned (no --expect): {', '.join(unpinned)}")

    # ---- Build-base gate ----
    # The md5 says "is this the same file". It never says "has this moved since",
    # and that second question is the one asked six weeks later. Only the person
    # running this command knows the answer -- this tool has no idea which of the
    # ~30 repos the artifact came out of -- and by the time anyone asks, it is
    # gone: for a stamped `.amxx` or the C++ side, rebuilding candidates and
    # comparing md5s returns a mismatch for the CORRECT base. So it is required,
    # with a loud, explicit opt-out rather than a silent optional field -- and
    # required for KTPAMXX's reproducible in-tree plugins too, because a recorded
    # base is what makes their rebuild-and-compare check a one-liner.
    try:
        bases = parse_base_pins(args.base)
    except ValueError as ex:
        sys.exit(f"FATAL: {ex}")
    stray = sorted(set(bases) - {a.basename for a in artifacts})
    if stray:
        sys.exit(f"FATAL: --base names artifacts not in this wave: {', '.join(stray)}. "
                 "(Nothing staged.)")
    unbased = [a for a in artifacts if a.basename not in bases]
    if unbased and not args.allow_missing_base:
        print("FATAL: no --base (build base) for: "
              f"{', '.join(a.basename for a in unbased)}", file=sys.stderr)
        print("The wave ledger would record the md5 and nothing about where it came from, so", file=sys.stderr)
        print('"has this moved since?" becomes unanswerable -- and it stays unanswerable, because', file=sys.stderr)
        print("a `.amxx` from its own repo's compile.sh bakes a per-minute BUILD_TIME and the", file=sys.stderr)
        print("C++ side bakes a build-id and __DATE__: rebuilding candidate commits and comparing", file=sys.stderr)
        print("md5s returns a MISMATCH for the base that actually built it. (KTPAMXX's in-tree", file=sys.stderr)
        print("plugins are the exception -- byte-reproducible against the same amxxpc.) Supply it:", file=sys.stderr)
        for a in unbased:
            guess = detect_build_base(a.local_path)
            hint = (f"   # that tree's HEAD is {guess} -- CHECK it is what you built"
                    if guess else "   # no git tree beside the artifact; take it from where you built")
            print(f"  --base {a.basename}=<owner/repo@sha>{hint}", file=sys.stderr)
        sys.exit("Or --allow-missing-base to stage a wave whose origin is deliberately "
                 "unrecorded. (Nothing staged.)")
    if unbased:
        print("WARNING: --allow-missing-base -- no build base for "
              f"{', '.join(a.basename for a in unbased)}.")
        print("  The ledger will read NOT RECORDED for these, and for a stamped `.amxx` or the C++")
        print("  side that is permanent: the base cannot be found later by rebuilding and comparing.")
        print("  KTPAMXX's in-tree plugins can still be found that way, against the same amxxpc.")

    print(f"Artifacts ({len(artifacts)}):")
    for a in artifacts:
        pin = " [pinned]" if a.basename in expect else ""
        print(f"  {a.basename} -> dod-*/{a.remote_dir}/  ({a.size}B, md5 {a.md5}){pin}")
        print(f"      built from {bases.get(a.basename) or 'NOT RECORDED'}")
    targets = _target_instances(host_keys, port_filter)
    if port_filter is None:
        print(f"Targets: {len(targets)} active instances across {len(host_keys)} host(s).\n")
    else:
        listed = ", ".join(f"{hk}:{p}" for hk, p in targets)
        print(f"Targets: {len(targets)} instance(s) -- NARROWED by --ports: {listed}")
        print("  ** This is NOT a fleet wave. The other instances keep their current build. **\n")

    # ---- Native-resolution gate (before anything is staged) ----
    # The md5 gates ask "is this the artifact we reviewed". None of them asks
    # whether the fleet can LOAD it. A plugin from a newer commit than the
    # fielded module is not a degraded plugin; it is no plugin, on every
    # instance, with nothing on the host to say so.
    allowed_natives = sorted({n.strip() for n in args.allow_native if n.strip()})
    if args.allow_native and not allowed_natives:
        sys.exit("FATAL: --allow-native needs a native name. (Nothing staged.)")
    bad = [n for n in allowed_natives if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n)]
    if bad:
        sys.exit(f"FATAL: --allow-native takes one native name per flag, not {bad}. (Nothing staged.)")
    if allowed_natives and args.allow_unresolved_natives:
        sys.exit("FATAL: --allow-native and --allow-unresolved-natives together -- the second "
                 "turns the whole gate off, so the first would record a scope that did not "
                 "apply. Pick one. (Nothing staged.)")
    natives_skipped = False
    if not any(a.basename.endswith(".amxx") for a in artifacts):
        pass
    elif args.allow_unresolved_natives:
        natives_skipped = True
        print("Preflight: native resolution SKIPPED (--allow-unresolved-natives).")
        print("  Only safe if the MODULE half of this wave activates at the same restart.")
        print("  If it does not, the plugin will not load on any instance and nothing will say so.\n")
    else:
        print("Preflight: resolving each plugin's natives against the FIELDED modules...")
        nfind, nerr = native_resolution(host_keys, artifacts, port_filter)
        if nerr:
            for hk, p, name, msg in nerr:
                where = f"[{hk}:{p}]" if p else f"[{hk or 'local'}]"
                print(f"  {where} {name or ''} {msg}", file=sys.stderr)
            sys.exit("FATAL: could not resolve natives on every target -- aborting "
                     "(nothing staged). A gate that cannot see is not a gate that agrees.")
        if allowed_natives:
            used = {n for _, _, _, missing in nfind for n in missing if n in allowed_natives}
            nfind = [(hk, p, name, [n for n in missing if n not in allowed_natives])
                     for hk, p, name, missing in nfind]
            nfind = [f for f in nfind if f[3]]
            for n in allowed_natives:
                if n in used:
                    print(f"  WARNING: --allow-native {n}: unresolved on the fleet, let through "
                          "by name (recorded in the ledger).")
                else:
                    print(f"  note: --allow-native {n} was not needed -- it resolves on every target.")
        if nfind:
            print("FATAL: this plugin calls natives the FIELDED modules do not export:",
                  file=sys.stderr)
            for hk, p, name, missing in nfind:
                print(f"  [{hk}:{p}] {name}: {', '.join(missing)}", file=sys.stderr)
            print("", file=sys.stderr)
            print("AMXX resolves the natives table at LOAD, so this does not degrade the plugin --", file=sys.stderr)
            print("it makes the whole plugin ps_bad_load on every instance above, at one restart,", file=sys.stderr)
            print("and nothing on the host reports it. A runtime `if` in front of the call does not", file=sys.stderr)
            print("help: the reference is in the table whether the branch is taken or not.", file=sys.stderr)
            print("", file=sys.stderr)
            print("Almost always this means the MODULE half of the wave was not staged with the", file=sys.stderr)
            print("plugin half. Stage both in this one invocation and they activate together, which", file=sys.stderr)
            print("is also when --allow-unresolved-natives is the right flag -- the mid-state never", file=sys.stderr)
            print("runs. Staging the plugin alone and the module 'next time' is the outage.", file=sys.stderr)
            print("If you have shown the fielded build provides one of these names, --allow-native",
                  file=sys.stderr)
            print("NAME lets that one name through and keeps the gate on for the rest.", file=sys.stderr)
            sys.exit("Aborting (nothing staged).")
        print(f"  clean -- every native resolves on {len(targets)} instance(s).\n")

    # ---- Module-dependency gate (before anything is staged) ----
    # A plugin and a module ship in separate waves. One instance that missed the
    # module wave would take the plugin and fail every call through it, all day.
    mismatch_reason = None
    if args.allow_module_mismatch is not None:
        mismatch_reason = args.allow_module_mismatch.strip()
        if not mismatch_reason:
            sys.exit("FATAL: --allow-module-mismatch needs a reason. (Nothing staged.)")
    if any(_dep_matches(d, a.basename) for a in artifacts for d in MODULE_DEPENDENCIES):
        print("Preflight: checking each plugin's module dependency on every target...")
        dfind, derr = module_dependencies(host_keys, artifacts, port_filter)
        if derr:
            for hk, p, name, msg in derr:
                where = f"[{hk}:{p}]" if p else f"[{hk or 'local'}]"
                print(f"  {where} {name or ''} {msg}", file=sys.stderr)
            sys.exit("FATAL: could not establish every target's module build -- aborting "
                     "(nothing staged). A gate that cannot see is not a gate that agrees.")
        if dfind and mismatch_reason:
            print(f"WARNING: --allow-module-mismatch: {mismatch_reason}")
            for hk, p, plugin, module, have, _dep in dfind:
                print(f"  [{hk}:{p}] {plugin} on {module} {have}")
            print()
        elif dfind:
            print("FATAL: this plugin build needs a module build these instances will not run:",
                  file=sys.stderr)
            seen = set()
            for hk, p, plugin, module, have, _dep in dfind:
                if (hk, p, plugin, module) in seen:
                    continue
                seen.add((hk, p, plugin, module))
                print(f"  [{hk}:{p}] {plugin} needs an approved {module}; it has {have}",
                      file=sys.stderr)
            for d in MODULE_DEPENDENCIES:
                if any(f[5] is d for f in dfind):
                    print(f"\n{dependency_trigger(d)} needs {d.module} md5 in "
                          f"{{{', '.join(sorted(d.allowed_md5))}}}: {d.why}.", file=sys.stderr)
            print("Stage the module to those instances first (or in this same invocation), "
                  "or narrow --hosts/--ports to the instances that have it.", file=sys.stderr)
            sys.exit('Aborting (nothing staged). --allow-module-mismatch "<reason>" overrides.')
        else:
            print(f"  clean -- every target runs an approved module build ({len(targets)} instance(s)).\n")

    # ---- Dropped-native gate (before anything is staged) ----
    # The gate above only reads plugins, so a module-only wave skipped it entirely:
    # a module that drops a native the live plugins call staged cleanly.
    dropped_reason = None
    if args.allow_dropped_natives is not None:
        dropped_reason = args.allow_dropped_natives.strip()
        if not dropped_reason:
            sys.exit("FATAL: --allow-dropped-natives needs a reason. (Nothing staged.)")
    if _wave_modules(artifacts):
        print("Preflight: checking the LIVE plugins against what each incoming module exports...")
        dfind, derr = dropped_natives(host_keys, artifacts, port_filter)
        if derr:
            for hk, p, name, msg in derr:
                where = f"[{hk}:{p}]" if p else f"[{hk or 'local'}]"
                print(f"  {where} {name or ''} {msg}", file=sys.stderr)
            sys.exit("FATAL: could not read every target's plugins and modules -- aborting "
                     "(nothing staged). A gate that cannot see is not a gate that agrees.")
        lines = [f"  [{hk}:{p}] {plugin}: " + ", ".join(f"{n} (was in {m})" for n, m in hits)
                 for hk, p, plugin, hits in dfind]
        if dfind and dropped_reason:
            print(f"WARNING: --allow-dropped-natives: {dropped_reason}")
            print("\n".join(lines) + "\n")
        elif dfind:
            print("FATAL: an incoming module no longer exports natives these LIVE plugins call:",
                  file=sys.stderr)
            print("\n".join(lines), file=sys.stderr)
            print("\nEach plugin above goes ps_bad_load at the swap, on that instance, and nothing "
                  "on the host reports it.", file=sys.stderr)
            print("Restore the native in the module, or stage the plugin builds that no longer "
                  "call it in this same invocation.", file=sys.stderr)
            sys.exit('Aborting (nothing staged). --allow-dropped-natives "<reason>" overrides.')
        else:
            print(f"  clean -- every live plugin's natives survive on {len(targets)} instance(s).\n")

    # ---- Wave-time runner gate ----
    # The drift checker answers "has the runner fallen behind the FLEET". It
    # cannot answer "is the runner holding the build I am about to wave" -- on
    # 2026-08-03 the runner was newer than the fleet by mtime and still two
    # versions behind the reviewed artifact. That question only exists here.
    expect_runner = {}
    for e in args.expect_runner:
        if "=" not in e:
            sys.exit(f"FATAL: --expect-runner must be BASENAME=MD5, got '{e}'")
        k, v = e.split("=", 1)
        expect_runner[k.strip()] = v.strip().lower()
    refuse_stray("--expect-runner", expect_runner, artifacts)

    staged_testmode = [a.basename for a in artifacts if a.basename in RUNNER_TESTMODE_PLUGINS]
    unchecked = [b for b in staged_testmode if b not in expect_runner]

    if expect_runner and args.dry_run:
        print("Runner gate: WOULD check the Tier-2 runner for:")
        for name, want in sorted(expect_runner.items()):
            print(f"  {name} == {want}")
        print(f"  (host {RUNNER_USER}@{RUNNER_HOST or '<KTP_TIER2_SSH_HOST unset -- would be FATAL>'})\n")
    elif expect_runner:
        if not RUNNER_HOST:
            sys.exit("FATAL: --expect-runner given but KTP_TIER2_SSH_HOST is unset -- the gate "
                     "cannot run. Set it, or drop --expect-runner. (Nothing staged.)")
        print("Runner gate: checking the Tier-2 runner holds the matching TEST-mode build(s)...")
        try:
            got = runner_md5s(sorted(expect_runner))
        except Exception as ex:
            sys.exit(f"FATAL: could not read the Tier-2 runner ({RUNNER_USER}@{RUNNER_HOST}): {ex!r}\n"
                     "Aborting -- an unverifiable gate is not a passed gate. (Nothing staged.)")
        bad = []
        for name, want in sorted(expect_runner.items()):
            have = got.get(name)
            if have is None:
                bad.append((name, "ABSENT", want))
            elif have != want:
                bad.append((name, have, want))
            else:
                print(f"  {name}: {have} OK")
        if bad:
            print("FATAL: the Tier-2 runner does not hold the expected TEST-mode build:", file=sys.stderr)
            for name, have, want in bad:
                print(f"  {name}: runner has {have}, expected {want}", file=sys.stderr)
            sys.exit("Restage the runner's test build first, then re-run. (Nothing staged.)")
        print("  runner matches.\n")
    elif staged_testmode and not args.no_runner_check:
        print("WARNING: staging a plugin with a KTP_TEST_MODE runner build and no --expect-runner:")
        for b in staged_testmode:
            print(f"  {b}")
        print("  The next Tier-2 run would certify a build that is not the one being waved.")
        print("  Pass --expect-runner NAME=<test-mode md5>, or --no-runner-check to accept.\n")
    if unchecked and expect_runner and not args.no_runner_check:
        print(f"WARNING: staged but not runner-checked: {', '.join(unchecked)}\n")

    if args.dry_run:
        print("DRY-RUN: nothing staged and nothing written. The gates above read the fleet; "
              "run again without --dry-run to stage.")
        if args.pull_live:
            print("  --pull-live was not run: no live build was downloaded.")
        return

    # ---- Pull the live artifacts before overwriting them ----
    # The fleet has no rollback copies. This is the last moment they exist.
    if args.pull_live:
        print(f"Pulling LIVE artifacts to {args.pull_live} before staging...")
        saved, pull_errs = pull_live(host_keys, artifacts, args.pull_live, port_filter)
        for hk, p, base, md5, local, stamp in saved:
            print(f"  [{hk}:{p}] {base} md5 {md5} built {stamp or 'NO STAMP'} "
                  f"-> {os.path.basename(local)}")
        if pull_errs:
            print("FATAL: could not preserve every live artifact:", file=sys.stderr)
            for hk, p, base, err in pull_errs:
                print(f"  [{hk}:{p or '-'}] {base or '-'}: {err}", file=sys.stderr)
            sys.exit("Aborting -- NOTHING STAGED. A stage with no rollback copy is one-way.")
        distinct = sorted({m for _, _, _, m, _, _ in saved})
        print(f"  preserved {len(saved)} file(s), {len(distinct)} distinct md5(s).")
        if len(distinct) > len(artifacts):
            print("  ** The target instances are NOT uniform -- more distinct md5s than artifacts. **")
        # One stamp per basename is the uniform case. More than one means the
        # instances are running different builds of it, which the md5 count
        # above may miss when two builds share a stamp.
        outgoing = {}
        for _, _, base, _, _, stamp in saved:
            outgoing.setdefault(base, set()).add(stamp)
        for base, stamps in sorted(outgoing.items()):
            if len(stamps) > 1:
                print(f"  ** {base}: {len(stamps)} distinct outgoing build stamps: "
                      f"{sorted(s or 'NO STAMP' for s in stamps)} **")
        print()

    def record(partial=None):
        return ledger.record_wave(
            [{"basename": a.basename, "md5": a.md5, "remote_dir": a.remote_dir,
              "version": row_versions.get(a.basename), "base": bases.get(a.basename),
              # The stamp the INCOMING build baked, read from the file being
              # staged. Pairs with `base`: together they are the two inputs that
              # reproduce this md5, and neither is recoverable later.
              "build_time": build_stamp(a.local_path),
              # And what it replaces, so a rollback can rebuild the outgoing
              # build too. Only populated when --pull-live ran.
              "replaces_build_time": sorted(
                  {s for _, _, b, _, _, s in (saved if args.pull_live else [])
                   if b == a.basename and s}) or None}
             for a in artifacts],
            hosts=host_keys, targets=len(targets), narrowed=port_filter is not None,
            instances=[f"{hk}:{p}" for hk, p in targets],
            emergency=args.emergency.strip() if args.emergency else None, partial=partial,
            module_mismatch=mismatch_reason,
            dropped_natives=dropped_reason,
            allowed_natives=allowed_natives or None,
            natives_gate_skipped=natives_skipped)

    # ---- Stage + mode-match ----
    # Again here: --pull-live and the gates above can run long enough to reach the window.
    refuse_in_swap_window()
    outcomes, missing = stage(host_keys, artifacts, args.parallel, port_filter)
    fails = sum(1 for o in outcomes if o.status in d2f.FAIL_STATUSES)
    if fails or missing:
        remaining = unwind_failed_stage(outcomes, artifacts, keep=args.allow_existing_new,
                                        targets=targets)
        if not remaining:
            sys.exit("\n*** STAGING FAILED -- see summary above. No .new of this wave is left on "
                     "any instance; nothing will activate at 03:00. ***")
        will = sorted({f"{hk}:{p}" for hk, p, _ in remaining})
        why = ("--allow-existing-new: a deliberate stack is not unpicked"
               if args.allow_existing_new else "removal could not be confirmed")
        try:
            where = f"Recorded as a PARTIAL wave: {record(partial={'will_activate': will, 'reason': why})}"
        except Exception as ex:
            where = f"COULD NOT RECORD the partial wave: {ex!r}"
        print(f"\n{where}", file=sys.stderr)
        sys.exit(f"\n*** STAGING FAILED -- PARTIAL: {len(will)} instance(s) WILL ACTIVATE this "
                 f"wave at 03:00 ({why}): {', '.join(will)}. Take it back with --unstage, or "
                 "finish the stage. ***")

    # ---- Record the intent, so the row flip has something to be gated against ----
    # Written after the stage succeeds: a wave that did not land has no row to
    # flip. Written before the steps below, so an interrupt there cannot leave a
    # staged wave that the ledger does not know about.
    try:
        ledger_path = record()
        print(f"\nWave recorded: {ledger_path}")
    except (Exception, KeyboardInterrupt) as ex:
        print(f"\nWARNING: could not record the wave for the row-flip gate: {ex!r}", file=sys.stderr)
        print("  The stage is fine; only the morning-after gate is unarmed. Record it by hand:",
              file=sys.stderr)
        # The base rides into the fallback command too. This branch is the one
        # moment the base exists only in this process's memory, and a hand-record
        # line that drops it loses the field permanently.
        print("  " + hand_record_command(artifacts, bases, host_keys, targets,
                                         port_filter is not None), file=sys.stderr)

    try:
        print("\nMode-matching .new permissions to the live files...")
        mm_err = mode_match(host_keys, artifacts, port_filter)
        if mm_err:
            for hk, e in mm_err.items():
                print(f"  [{hk}] mode-match error: {e}", file=sys.stderr)
            print("  (files ARE staged + md5-correct; only the chmod pass hit an error -- verify perms.)")
        else:
            print("  done.")

        print("\nWriting each instance's staged manifest (the nightly swap checks every .new against it)...")
        unwritten, man_err = write_manifests(host_keys, artifacts, port_filter)
        for hk, e in man_err.items():
            print(f"  [{hk}] manifest error: {e}", file=sys.stderr)
        if unwritten:
            print(f"  WARNING: no manifest line on {len(unwritten)} instance(s): "
                  f"{', '.join(f'{hk}:{p}' for hk, p in unwritten)}", file=sys.stderr)
            print("  Those .new files are staged and md5-correct; the swap takes them unchecked "
                  "and logs that it did.", file=sys.stderr)
        else:
            print("  done.")
    except KeyboardInterrupt:
        sys.exit("\n*** INTERRUPTED after the stage. The wave IS staged and activates at the next "
                 "03:00 ET swap; its permissions and staged manifests may be incomplete, and the "
                 "swap takes a file with no manifest line unchecked. --unstage takes it back. ***")

    # ---- Next-step hint ----
    is_module = any(a.remote_dir.endswith(("dlls", "modules")) for a in artifacts)
    is_engine = any(a.remote_dir == "serverfiles" for a in artifacts)
    is_plugin = any(a.remote_dir.endswith("plugins") for a in artifacts)
    print("\n" + "=" * 70)
    print(f"WAVE STAGED: {len(artifacts)} artifact(s) x {len(targets)} instances. "
          + success_banner(unpinned, args.allow_existing_new, bool(mm_err), bool(unwritten)))
    print("Activates at the next 03:00 ET nightly swap. No restart performed.")
    print("\nMorning-after (AFTER activation + this verify passes -- the runner mirrors the")
    print("LIVE fleet, so update it only once the fleet is confirmed on the new build):")
    for line in morning_after_commands():
        print(line)
    if is_module or is_engine:
        print("  + re-sync the tier-2 runner STACK (module/engine changed) -- see scripts/README.md, "
              "sync-runner-stack.py.")
    if is_plugin:
        testmode = ", ".join(sorted(p.removesuffix(".amxx") for p in RUNNER_TESTMODE_PLUGINS))
        print("  + if this wave includes a plugin with a KTP_TEST_MODE runner build")
        print(f"    ({testmode}), restage that plugin's TEST-mode binary to")
        print("    the tier-2 runner + bump its pin (e.g. EXPECTED_KTPMATCHHANDLER_VERSION). Others need nothing.")
    print("=" * 70)


if __name__ == "__main__":
    main()
