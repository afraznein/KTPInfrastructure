#!/usr/bin/env python3
"""KTP scheduled-verification framework.

A reusable harness for cron-driven status checks that post to Discord ONLY
when something needs operator attention. Add new verification suites by
defining a list of `Check` callables in a function and wiring it up via
the `--suite` CLI argument.

Conventions inherited from existing KTP cron scripts:
  - /etc/ktp/discord-relay.conf provides RELAY_URL + AUTH_SECRET
  - Default alert channel = scheduled-report channel (1498813261263405097)
  - State files (when needed) live in /var/lib/ktp-soak-verify/
  - Logs go to /var/log/ktp-soak-verify-<suite>.log

Aggregation rules:
  - Any RED       → red embed, post
  - Any YELLOW    → orange embed, post (unless --quiet-yellow)
  - All GREEN/SKIP → silent exit (--always-post overrides for testing)

post-restart runs `ktp-verify-deploy --check-runtime`. The rcon password comes
from $KTP_RCON_PASSWORD if set, else is read at run time from the distributor's
dodserver.cfg ($KTP_RCON_CFG, default /home/dod/distribute/dodserver.cfg) and
handed to the verify child's environment only. If it cannot be read (no file,
not exactly one rcon_password line, empty value) the disk checks still run, the
suite posts RED, and the exit code is 5.

Usage:
  ktp-soak-verify --suite post-matchday
  ktp-soak-verify --suite post-matchday --dry-run    # print embed, don't POST
  ktp-soak-verify --suite post-matchday --always-post # green also posts
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, List, Optional
from zoneinfo import ZoneInfo


# ──────────────────────────────────────────────────────────────────────────
# Status + Check primitives
# ──────────────────────────────────────────────────────────────────────────

class Status:
    GREEN  = "green"
    YELLOW = "yellow"
    RED    = "red"
    SKIP   = "skip"


@dataclass
class CheckResult:
    name: str
    status: str  # Status.*
    summary: str  # short one-line for the embed field
    detail: Optional[str] = None  # longer text, included in detail block


@dataclass
class SuiteResult:
    suite: str
    checks: List[CheckResult] = field(default_factory=list)
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    exit_code: int = 0  # non-zero: main() returns it even after a successful post

    @property
    def overall(self) -> str:
        if any(c.status == Status.RED for c in self.checks):
            return Status.RED
        if any(c.status == Status.YELLOW for c in self.checks):
            return Status.YELLOW
        return Status.GREEN


def sh(cmd: str, timeout: int = 30, env: Optional[dict] = None) -> tuple[int, str, str]:
    """Run a shell command; return (returncode, stdout, stderr)."""
    try:
        p = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout, env=env
        )
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", f"timeout after {timeout}s"


_FIRST_STAGE = "@@first-stage-rc="


def count_of(cmd: str, timeout: int = 30) -> Optional[int]:
    """The number a `... | wc -l` pipeline printed, or None if it did not finish.

    The pipeline's own status is wc's, so a find or journalctl that failed still
    counts zero; its first stage's status is read separately and must be 0.
    """
    wrapped = "bash -c " + shlex.quote(f'{cmd}; echo "{_FIRST_STAGE}${{PIPESTATUS[0]}}"')
    rc, out, _ = sh(wrapped, timeout=timeout)
    lines = [ln.strip() for ln in out.splitlines()]
    if rc != 0 or len(lines) != 2 or lines[1] != f"{_FIRST_STAGE}0" or not lines[0].isdigit():
        return None
    return int(lines[0])


def uncounted(name: str, what: str) -> CheckResult:
    # A count that never came back is not a zero.
    return CheckResult(name=name, status=Status.RED,
                       summary=f"could not count {what} (command failed or timed out)")


MATCHDAY_TZ = ZoneInfo("America/New_York")


def matchday_anchor(now: datetime) -> datetime:
    """Sunday 12:00 ET of the most recent matchday at or before `now`."""
    local = now.astimezone(MATCHDAY_TZ)
    days_back = (local.weekday() - 6) % 7
    anchor = (local - timedelta(days=days_back)).replace(
        hour=12, minute=0, second=0, microsecond=0)
    if anchor > local:
        anchor -= timedelta(days=7)
    return anchor


# ──────────────────────────────────────────────────────────────────────────
# Game rcon password, read at run time for `ktp-verify-deploy --check-runtime`
# ──────────────────────────────────────────────────────────────────────────

# The distributor's copy is what every instance's dodserver.cfg is pushed from,
# so reading it here adds no new copy of the secret anywhere.
RCON_ENV = "KTP_RCON_PASSWORD"
RCON_CFG_ENV = "KTP_RCON_CFG"
RCON_CFG_DEFAULT = "/home/dod/distribute/dodserver.cfg"

# The suite still runs the disk checks without it, posts RED, and main() exits
# with this, so a missing credential can never read as a quiet night.
EXIT_RCON_SOURCE_REFUSED = 5

VERIFY_OUT_DIR = "/tmp"


class RconSourceError(Exception):
    """The rcon password could not be read unambiguously. The message never
    carries the value."""


def _cfg_value(rest: str) -> str:
    rest = rest.strip()
    if rest.startswith('"'):
        end = rest.find('"', 1)
        return rest[1:] if end < 0 else rest[1:end]
    head = rest.split("//", 1)[0].split()
    return head[0] if head else ""


def read_rcon_password(path: str) -> str:
    """Return the single `rcon_password` value in a GoldSrc cfg, or raise."""
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        raise RconSourceError(f"cannot read {path}: {e.strerror or type(e).__name__}") from None
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    values = []
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if parts and parts[0].lower() == "rcon_password":
            values.append(_cfg_value(parts[1] if len(parts) > 1 else ""))
    if len(values) != 1:
        raise RconSourceError(
            f"{path} has {len(values)} rcon_password lines; exactly 1 is required")
    if not values[0]:
        raise RconSourceError(f"{path} sets rcon_password to an empty value")
    return values[0]


def verify_child_env() -> tuple[Optional[dict], Optional[str]]:
    """Environment for the verify child, or (None, why) when the password is
    unavailable. An already-set env var wins; otherwise the cfg is read. The
    value goes into the copy only, never into this process's environment."""
    if os.environ.get(RCON_ENV):
        return dict(os.environ), None
    path = os.environ.get(RCON_CFG_ENV) or RCON_CFG_DEFAULT
    try:
        password = read_rcon_password(path)
    except RconSourceError as e:
        return None, str(e)
    env = dict(os.environ)
    env[RCON_ENV] = password
    return env, None


def _redact(text: str, secret: Optional[str]) -> str:
    return text.replace(secret, "<redacted>") if secret and text else text


# ──────────────────────────────────────────────────────────────────────────
# Discord posting
# ──────────────────────────────────────────────────────────────────────────

DEFAULT_ALERT_CHANNEL = "1498813261263405097"  # scheduled-report

# KTP embed color palette (matches KTPMatchHandler conventions)
COLORS = {
    Status.GREEN:  5763719,   # #57F287
    Status.YELLOW: 16763904,  # #FFCC00 — the fleet canon (ktp_alert_routing.KTP_YELLOW)
    Status.RED:    15548997,  # #ED4245
}


def load_relay_conf(path: str = "/etc/ktp/discord-relay.conf") -> dict[str, str]:
    """Parse bash-sourceable KEY=VALUE conf. Strips surrounding shell quotes
    on values — `RELAY_URL="https://..."` and `RELAY_URL='https://...'` both
    yield `https://...`. Without this, urllib treats `"https` as a literal
    URL scheme and fails with `unknown url type`."""
    conf: dict[str, str] = {}
    if not os.path.exists(path):
        return conf
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                v = v.strip()
                # Strip matching surrounding quotes (single or double).
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                    v = v[1:-1]
                conf[k.strip()] = v
    return conf


def build_embed(suite: SuiteResult) -> dict:
    """Render a SuiteResult as a Discord embed payload."""
    color = COLORS.get(suite.overall, COLORS[Status.GREEN])
    emoji = {Status.GREEN: "✅", Status.YELLOW: "⚠", Status.RED: "🔴", Status.SKIP: "⏭"}

    title_status = {
        Status.RED:    "FAIL",
        Status.YELLOW: "WARN",
        Status.GREEN:  "OK",
    }[suite.overall]

    fields = []
    for c in suite.checks:
        glyph = emoji.get(c.status, "❓")
        fields.append({
            "name": f"{glyph} {c.name}",
            "value": c.summary[:1024],
            "inline": False,
        })

    embed = {
        "title": f"KTP soak verify — {suite.suite} — {title_status}",
        "color": color,
        "timestamp": suite.started_at.isoformat(),
        "footer": {"text": f"ktp-soak-verify · {suite.overall.upper()}"},
        "fields": fields[:25],  # Discord cap
    }

    # Concatenate all "detail" fields into the description if any exist.
    detail_lines = [f"**{c.name}**\n{c.detail}" for c in suite.checks if c.detail]
    if detail_lines:
        desc = "\n\n".join(detail_lines)
        embed["description"] = desc[:4000]  # Discord cap

    return embed


def post_to_discord(embed: dict, channel_id: str, relay_url: str, auth_secret: str) -> tuple[bool, str]:
    """POST a Discord embed via the KTP relay. Returns (success, response_text).

    Relay expects camelCase `channelId` field, NOT snake_case. Source-of-truth
    is /usr/local/bin/ktp-report-core's `post_to_discord` on game hosts. See
    memory `scheduled_report_channel.md` for the canonical POST shape.
    """
    payload = json.dumps({
        "channelId": channel_id,
        "embeds": [embed],
    }).encode("utf-8")
    req = urllib.request.Request(
        relay_url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Relay-Auth": auth_secret,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return (200 <= resp.status < 300), resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


# ──────────────────────────────────────────────────────────────────────────
# Suite: post-matchday
# ──────────────────────────────────────────────────────────────────────────

def suite_post_matchday() -> SuiteResult:
    """Verify HLTV F+A architecture is healthy after Sunday matchday.

    Runs Monday morning. Sunday matchday window is "Sunday 12:00 ET" through
    "Monday 00:00 ET" (rough envelope; actual matches typically 19:00-23:00).
    """
    result = SuiteResult(suite="post-matchday")

    # One anchor for journalctl and find alike. Both read `@<epoch>` as an
    # absolute instant, so neither depends on the box's own time zone.
    sunday = matchday_anchor(datetime.now(timezone.utc))
    since = f"@{int(sunday.timestamp())}"
    since_label = sunday.strftime("%Y-%m-%d 12:00 ET")

    # ── 1. Renamer service ──
    rc, out, _ = sh("systemctl is-active hltv-demo-renamer 2>/dev/null")
    result.checks.append(CheckResult(
        name="Renamer service active",
        status=Status.GREEN if out == "active" else Status.RED,
        summary=f"systemctl is-active = `{out}`",
    ))

    # ── 2. state.json open_windows ──
    state_path = "/var/lib/hltv-demo-renamer/state.json"
    try:
        with open(state_path) as f:
            state = json.load(f)
        ow = len(state.get("open_windows", []))
        lo = len(state.get("log_offsets", {}))
        if ow == 0 and lo > 0:
            result.checks.append(CheckResult(
                name="No abandoned windows",
                status=Status.GREEN,
                summary=f"open_windows=0 · log_offsets={lo}",
            ))
        elif ow > 0:
            result.checks.append(CheckResult(
                name="No abandoned windows",
                status=Status.YELLOW,
                summary=f"⚠ {ow} abandoned windows · log_offsets={lo}",
                detail=json.dumps(state.get("open_windows", [])[:5], indent=2),
            ))
        else:
            result.checks.append(CheckResult(
                name="No abandoned windows",
                status=Status.YELLOW,
                summary=f"log_offsets=0 — renamer not tracking any HLTV logs",
            ))
    except Exception as e:
        result.checks.append(CheckResult(
            name="No abandoned windows",
            status=Status.RED,
            summary=f"failed to read state.json: {e}",
        ))

    # ── 3. Renames since Sunday matchday ──
    rename_count = count_of(
        f'journalctl -u hltv-demo-renamer --since "{since}" --no-pager 2>&1 | grep "Renamed:" | wc -l'
    )
    if rename_count is None:
        result.checks.append(uncounted(f"Renames since {since_label}", "renames"))
    elif rename_count > 0:
        # Get a sample of canonical names to verify single-friendly format
        _, sample, _ = sh(
            f'journalctl -u hltv-demo-renamer --since "{since}" --no-pager 2>&1 | grep "Renamed:" | tail -3'
        )
        result.checks.append(CheckResult(
            name=f"Renames since {since_label}",
            status=Status.GREEN,
            summary=f"{rename_count} successful renames",
            detail=sample[:1000] if sample else None,
        ))
    else:
        # Zero renames could mean: (a) no matches played Sunday (unusual but possible),
        # (b) renamer is broken. Differentiate by checking whether any auto-* files
        # were created during the window.
        n_auto = count_of(
            f"find /home/hltvserver/hlds/dod -maxdepth 1 -name 'auto_*.dem' -newermt '{since}' 2>/dev/null | wc -l"
        )
        if n_auto is None:
            result.checks.append(uncounted(f"Renames since {since_label}", "new auto-*.dem"))
        elif n_auto == 0:
            result.checks.append(CheckResult(
                name=f"Renames since {since_label}",
                status=Status.YELLOW,
                summary=f"0 renames AND 0 new auto-*.dem since Sunday — unusual; was matchday cancelled?",
            ))
        else:
            result.checks.append(CheckResult(
                name=f"Renames since {since_label}",
                status=Status.RED,
                summary=f"⚠ {n_auto} auto-*.dem produced but 0 renamed — renamer not seeing match windows",
            ))

    # ── 4. Renamer warnings since Sunday ──
    # Two distinct signals from the renamer (post-Bug 1 fix 2026-05-04):
    #   (a) "Deferred-rename abandon" — WARNING-level: window was deferred for
    #       >4h waiting on HLTV rotation that never came. Force-flushed as a
    #       combined name (no half marker). Rare; long-running session no rotate.
    #   (b) "no matching auto-* files" — WARNING-level: window had no candidate
    #       file AND no sibling demo extending into the window. Closest signal
    #       to a real recording loss the renamer can produce.
    #   (c) "Abandoning stale window" / "Orphaned window" — a match that never
    #       sent MATCH_WINDOW_CLOSE (cancelled, force-reset). Its demo is now
    #       flushed half-less; flag it so the flush gets a look.
    # The "HLTV did not rotate at half boundary; data is in the prior-half file"
    # log line is INTENTIONALLY EXCLUDED here — that's a single-file-match case
    # with data preserved, no operator action needed (was the bulk of the prior
    # YELLOW noise pre-fix).
    loss_count = count_of(
        f'journalctl -u hltv-demo-renamer --since "{since}" --no-pager 2>&1 '
        f'| grep -E "no matching auto-\\* files in mtime|Deferred-rename abandon|Abandoning stale window|Orphaned window" | wc -l'
    )
    if loss_count is None:
        result.checks.append(uncounted("Recording-loss / abandon warnings", "renamer warnings"))
    elif loss_count == 0:
        result.checks.append(CheckResult(
            name="Recording-loss / abandon warnings",
            status=Status.GREEN,
            summary=f"0 recording-loss / deferred-rename-abandon warnings since {since_label}",
        ))
    else:
        _, detail, _ = sh(
            f'journalctl -u hltv-demo-renamer --since "{since}" --no-pager 2>&1 '
            f'| grep -E "no matching auto-\\* files in mtime|Deferred-rename abandon|Abandoning stale window|Orphaned window" | head -10'
        )
        result.checks.append(CheckResult(
            name="Recording-loss / abandon warnings",
            status=Status.YELLOW,
            summary=f"⚠ {loss_count} recording-loss-shaped warnings — investigate per match_id+port",
            detail=detail[:1500] if detail else None,
        ))

    # ── 5. Errors / exceptions ──
    err_count = count_of(
        f'journalctl -u hltv-demo-renamer --since "{since}" --no-pager 2>&1 | grep -iE "error|fail|exception|traceback" | wc -l'
    )
    if err_count is None:
        result.checks.append(uncounted("No errors in journal", "renamer error lines"))
    elif err_count == 0:
        result.checks.append(CheckResult(
            name="No errors in journal",
            status=Status.GREEN,
            summary=f"0 error/fail/exception/traceback lines",
        ))
    else:
        _, detail, _ = sh(
            f'journalctl -u hltv-demo-renamer --since "{since}" --no-pager 2>&1 | grep -iE "error|fail|exception|traceback" | head -10'
        )
        result.checks.append(CheckResult(
            name="No errors in journal",
            status=Status.RED,
            summary=f"🔴 {err_count} error lines",
            detail=detail[:1500] if detail else None,
        ))

    # ── 6. Portal populated since Sunday ──
    portal_count = count_of(
        f'find /home/hltvserver/hlds/dod/demos -name "*.dem" -newermt "{since}" 2>/dev/null | wc -l'
    )
    if portal_count is None:
        result.checks.append(uncounted(f"Portal populated since {since_label}", "portal demos"))
    elif portal_count > 0:
        result.checks.append(CheckResult(
            name=f"Portal populated since {since_label}",
            status=Status.GREEN,
            summary=f"{portal_count} new .dem files in /demos/",
        ))
    elif rename_count == 0:
        # Consistent with a no-matchday-played weekend — skip rather than alarm
        result.checks.append(CheckResult(
            name=f"Portal populated since {since_label}",
            status=Status.SKIP,
            summary=f"0 new demos (matches the 0-renames signal — likely no matchday)",
        ))
    else:
        result.checks.append(CheckResult(
            name=f"Portal populated since {since_label}",
            status=Status.YELLOW,
            summary=f"⚠ {rename_count} renames but 0 new portal demos — organizer may have failed",
        ))

    # ── 7. Double-friendly sanity check (regression guard for the 1.5.11 fix) ──
    dbl_friendly = count_of(
        r'find /home/hltvserver/hlds/dod/demos -name "*.dem" -mmin -2880 2>/dev/null | xargs -I{} basename {} 2>/dev/null | grep -E "\-([A-Z]+[0-9]+)-\1" | wc -l'
    )
    if dbl_friendly is None:
        result.checks.append(uncounted("No double-friendly demos (1.5.11 regression check)",
                                       "double-friendly demos"))
    elif dbl_friendly == 0:
        result.checks.append(CheckResult(
            name="No double-friendly demos (1.5.11 regression check)",
            status=Status.GREEN,
            summary="0 demos with `-HOST-HOST` pattern in last 48h",
        ))
    else:
        _, detail, _ = sh(
            r'find /home/hltvserver/hlds/dod/demos -name "*.dem" -mmin -2880 2>/dev/null | xargs -I{} basename {} 2>/dev/null | grep -E "\-([A-Z]+[0-9]+)-\1" | head -5'
        )
        result.checks.append(CheckResult(
            name="No double-friendly demos (1.5.11 regression check)",
            status=Status.RED,
            summary=f"🔴 {dbl_friendly} double-friendly demos in last 48h — KTPInfrastructure 1.5.11 fix regressed",
            detail=detail[:1500] if detail else None,
        ))

    # ── 8. Organizer cron last run ──
    rc, out, _ = sh("tail -3 /var/log/ktp-demo-organize.log 2>/dev/null | grep -E 'Moved|Errors' | tail -1")
    if "Errors: 0" in out:
        result.checks.append(CheckResult(
            name="Organizer cron",
            status=Status.GREEN,
            summary=out[:200],
        ))
    elif "Errors:" in out:
        result.checks.append(CheckResult(
            name="Organizer cron",
            status=Status.YELLOW,
            summary=out[:200],
        ))
    else:
        result.checks.append(CheckResult(
            name="Organizer cron",
            status=Status.YELLOW,
            summary=f"unexpected log shape: {out[:200]}",
        ))

    # ── 9. HLTV restart timer last run ──
    # The timer fires twice daily (03:00 + 11:00 ET) and logs to systemd
    # journal, not a flat file. We want to confirm the most recent fire
    # produced a "restart complete" line and didn't error out.
    rc, completion, _ = sh(
        f'journalctl -u hltv-restart --since "{since}" --no-pager 2>/dev/null '
        '| grep -iE "scheduled restart complete|restart complete" | tail -1'
    )
    # Exclude the script's success summary line ("N succeeded, 0 failed") from
    # the error grep — without this filter, the literal string `failed` in the
    # success-context match triggers a false-positive YELLOW. Caught 2026-05-04
    # post-matchday: the restart logged `[03:00:01 EST] 24 succeeded, 0 failed`
    # and check 9 flagged that one line as an error. A real partial failure
    # would say `23 succeeded, 1 failed` — also matched, also (correctly) flagged.
    err_count_restart = count_of(
        f'journalctl -u hltv-restart --since "{since}" --no-pager 2>/dev/null '
        r'| grep -vE "succeeded, 0 failed$" '
        '| grep -iE "error|failed|fatal" | wc -l'
    )
    if err_count_restart is None:
        result.checks.append(uncounted("HLTV restart timer", "restart error lines"))
    elif completion and err_count_restart == 0:
        # Strip systemd journal prefix (date/host/unit) for readability
        m = re.search(r'\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[^]]*)\]\s*(.*)', completion)
        if m:
            line = f"{m.group(1)} — {m.group(2)}"
        else:
            line = completion[-200:]
        result.checks.append(CheckResult(
            name="HLTV restart timer",
            status=Status.GREEN,
            summary=line[:200],
        ))
    elif completion and err_count_restart > 0:
        result.checks.append(CheckResult(
            name="HLTV restart timer",
            status=Status.YELLOW,
            summary=f"⚠ completion seen but {err_count_restart} error/fail line(s) in journal",
            detail=completion[-500:] if completion else None,
        ))
    else:
        result.checks.append(CheckResult(
            name="HLTV restart timer",
            status=Status.YELLOW,
            summary=f"no 'restart complete' line in journal since {since_label}",
        ))

    # ── 10. KTPAntiCheat 0.4.x adoption ──
    rc, out, err = sh(
        "mysql hlstatsx -B -N -e \""
        "SELECT DATE(created_at), COUNT(DISTINCT steam_id) "
        "FROM ktp_ac_sessions WHERE created_at >= '2026-05-01' "
        "GROUP BY DATE(created_at) ORDER BY DATE(created_at);\" 2>/dev/null"
    )
    if rc == 0 and out:
        lines = out.strip().splitlines()
        summary = f"{len(lines)} day(s): " + ", ".join(
            l.replace("\t", "=") for l in lines
        )
        result.checks.append(CheckResult(
            name="0.4.x adoption (distinct steam_ids/day)",
            status=Status.GREEN,
            summary=summary[:500],
        ))
    else:
        result.checks.append(CheckResult(
            name="0.4.x adoption (distinct steam_ids/day)",
            status=Status.YELLOW,
            summary=f"mysql query failed: {err[:200] if err else 'no output'}",
        ))

    return result


# ──────────────────────────────────────────────────────────────────────────
# Suite registry — add new suites here
# ──────────────────────────────────────────────────────────────────────────

def suite_post_restart() -> SuiteResult:
    """Tier 2 deploy verification — runs nightly after 03:00 ET fleet restart.

    Diffs every game-server instance against ATL1:27015 (the canonical
    baseline). Catches the 2026-04-21 `.new`-swap-didn't-happen regression
    class plus its neighbors:
      - .new files lingering after restart → swap script gap
      - Plugin/.so hash drift across instances → manual deploy missed a host
      - Plugin/.so missing on a host → deploy never reached this region
      - Extra plugins/.so not in reference → stale leftover from old plugin

    Wraps `/usr/local/bin/ktp-verify-deploy --include-engine --out /tmp/verify_deploy_<ts>.json`
    and rolls the per-instance status into the suite's check rows.
    """
    result = SuiteResult(suite="post-restart")
    out_path = f"{VERIFY_OUT_DIR}/verify_deploy_{int(datetime.now().timestamp())}.json"

    env, why = verify_child_env()
    if env is None:
        # Run the disk checks anyway: a missing credential must not also cost
        # the hash verdict.
        result.exit_code = EXIT_RCON_SOURCE_REFUSED
        result.checks.append(CheckResult(
            name="Runtime check credential",
            status=Status.RED,
            summary=f"--check-runtime NOT run: {why}",
            detail=(f"${RCON_ENV} is unset and the rcon password is read from "
                    f"${RCON_CFG_ENV} (default {RCON_CFG_DEFAULT}). Only the on-disk "
                    "checks ran; no instance's loaded build was compared."),
        ))
        runtime_flag = ""
    else:
        runtime_flag = " --check-runtime"
    secret = env.get(RCON_ENV) if env else None

    # Read both streams: the refusal is the only thing that names why there is no report.
    rc, out, err = sh(
        f"/usr/local/bin/ktp-verify-deploy --include-engine{runtime_flag} --out {out_path}",
        timeout=600, env=env,
    )
    out, err = _redact(out, secret), _redact(err, secret)

    try:
        with open(out_path) as f:
            report = json.load(f)
    except Exception as e:
        _remove_quietly(out_path)
        said = "\n".join(s for s in (err, out) if s)
        result.checks.append(CheckResult(
            name="ktp-verify-deploy invocation",
            status=Status.RED,
            summary=f"failed to read verify-deploy output (exit {rc}): {e}",
            detail=said[-500:] if said else None,
        ))
        return result
    _remove_quietly(out_path)

    # Reference manifest sanity
    ref = report.get("reference", {})
    ref_size = ref.get("manifest_size", 0)
    if ref_size == 0:
        result.checks.append(CheckResult(
            name="Reference manifest",
            status=Status.RED,
            summary=f"reference {ref.get('host')}:{ref.get('port')} returned empty manifest",
        ))
        return result
    result.checks.append(CheckResult(
        name="Reference manifest",
        status=Status.GREEN,
        summary=f"{ref_size} files at {ref.get('label')} ({ref.get('host')}:{ref.get('port')})",
    ))

    # Lingering .new files at the reference itself
    ref_new = ref.get("lingering_new_files", [])
    if ref_new:
        result.checks.append(CheckResult(
            name="Reference instance .new files",
            status=Status.RED,
            summary=f"{len(ref_new)} unswapped .new file(s) at the reference — swap-script gap",
            detail="\n".join(ref_new[:20]),
        ))
    else:
        result.checks.append(CheckResult(
            name="Reference instance .new files",
            status=Status.GREEN,
            summary="0 unswapped .new files at reference",
        ))

    if runtime_flag:
        result.checks.append(runtime_coverage(report))

    # Per-status rollup across all instances
    counts = report.get("counts", {})

    # Per-status detail
    instances = report.get("instances", {})
    red_instances = [(l, d) for l, d in instances.items() if d.get("status") == "red"]
    yellow_instances = [(l, d) for l, d in instances.items() if d.get("status") == "yellow"]
    unreachable = [(l, d) for l, d in instances.items() if d.get("status") in ("unreachable", "error")]

    if red_instances:
        # Group by drift fingerprint so we report shared issues compactly
        from collections import Counter
        missing_paths = Counter()
        drift_paths = Counter()
        runtime_paths = Counter()
        new_file_count = 0
        for label, d in red_instances:
            for p in d.get("missing", []):
                missing_paths[p] += 1
            for x in d.get("drift", []):
                drift_paths[x.get("path")] += 1
            for name in d.get("runtime_missing") or []:
                runtime_paths[f"{name} (not loaded)"] += 1
            for x in d.get("runtime_drift") or []:
                runtime_paths[f"{x.get('plugin')} (loaded build differs)"] += 1
            if d.get("reapi_fatal"):
                runtime_paths["[ReAPI] FATAL: engine API mismatch (console log)"] += 1
            new_file_count += len(d.get("new_files", []))

        detail_lines = [f"{len(red_instances)} instances RED:"]
        if missing_paths:
            detail_lines.append("\nMissing-on-target (path → instance count):")
            for p, n in missing_paths.most_common(5):
                detail_lines.append(f"  {p}: {n}")
        if drift_paths:
            detail_lines.append("\nDrift (path → instance count):")
            for p, n in drift_paths.most_common(5):
                detail_lines.append(f"  {p}: {n}")
        if runtime_paths:
            detail_lines.append("\nRuntime vs reference (plugin → instance count):")
            for p, n in runtime_paths.most_common(5):
                detail_lines.append(f"  {p}: {n}")
        if new_file_count:
            detail_lines.append(f"\n.new files lingering across RED instances: {new_file_count}")

        result.checks.append(CheckResult(
            name="Hash/missing drift",
            status=Status.RED,
            summary=f"🔴 {len(red_instances)} instance(s) drifted from reference",
            detail="\n".join(detail_lines)[:1800],
        ))

    if yellow_instances:
        extra_paths = []
        for label, d in yellow_instances:
            for p in d.get("extra", []):
                extra_paths.append(f"  {label}: {p}")
        result.checks.append(CheckResult(
            name="Extra files (yellow)",
            status=Status.YELLOW,
            summary=f"⚠ {len(yellow_instances)} instance(s) have files not on reference",
            detail="\n".join(extra_paths[:20]) if extra_paths else None,
        ))

    if unreachable:
        # RED, so --quiet-yellow cannot hide an instance nobody looked at.
        result.checks.append(CheckResult(
            name="Unreachable instances",
            status=Status.RED,
            summary=f"⚠ {len(unreachable)} instance(s) unreachable",
            detail=", ".join(l for l, _ in unreachable),
        ))

    if not red_instances and not yellow_instances and not unreachable:
        result.checks.append(CheckResult(
            name="Fleet matches reference",
            status=Status.GREEN,
            summary=f"{counts.get('green', 0)} instance(s) match reference exactly",
        ))

    return result


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def runtime_coverage(report: dict) -> CheckResult:
    """How many instances actually answered `amx_ktp_versions`.

    The gate skips the runtime leg for the WHOLE fleet when the reference's own
    rcon fails, and calls a per-instance rcon failure yellow, which
    --quiet-yellow then silences. A wrong password would read GREEN on both
    counts, so coverage is reported here rather than inferred.
    """
    name = "Runtime check (amx_ktp_versions)"
    if not report.get("check_runtime"):
        return CheckResult(name, Status.RED,
                           "requested, but the report says the runtime leg did not run")
    ref_err = report.get("reference", {}).get("runtime_error")
    if ref_err:
        return CheckResult(name, Status.RED,
                           "reference rcon failed, so NO instance was compared",
                           detail=str(ref_err)[:500])
    instances = report.get("instances", {})
    answered = [l for l, d in instances.items()
                if d.get("runtime_count") and not d.get("runtime_error")]
    failed = sorted(l for l, d in instances.items() if d.get("runtime_error"))
    total = len(instances)
    summary = f"runtime checked {len(answered)}/{total} instances"
    if total and len(answered) == total:
        return CheckResult(name, Status.GREEN, summary)
    # RED even when most answered: an instance that did not answer had its loaded
    # build compared to nothing, and --quiet-yellow would hide a YELLOW.
    return CheckResult(name, Status.RED, summary,
                       detail=("rcon failed: " + ", ".join(failed)) if failed else None)


SUITES: dict[str, Callable[[], SuiteResult]] = {
    "post-matchday": suite_post_matchday,
    "post-restart":  suite_post_restart,
}


# ──────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--suite", required=True, choices=list(SUITES.keys()))
    ap.add_argument("--channel", default=DEFAULT_ALERT_CHANNEL,
                    help=f"Discord channel ID (default: {DEFAULT_ALERT_CHANNEL})")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print the embed JSON to stdout instead of POSTing")
    ap.add_argument("--always-post", action="store_true",
                    help="Post even if all checks are GREEN (default: silent on GREEN)")
    ap.add_argument("--quiet-yellow", action="store_true",
                    help="Don't post on YELLOW (only RED triggers a post)")
    args = ap.parse_args()

    suite_fn = SUITES[args.suite]
    result = suite_fn()

    # Always print human summary to stdout (cron captures to log)
    print(f"=== Suite: {result.suite} — {result.overall.upper()} ===")
    for c in result.checks:
        print(f"  [{c.status.upper():<6}] {c.name}: {c.summary}")
    print()

    # Decide whether to post
    should_post = (
        result.overall == Status.RED
        or (result.overall == Status.YELLOW and not args.quiet_yellow)
        or args.always_post
    )

    if not should_post:
        print(f"All checks {result.overall.upper()} — no Discord post needed (use --always-post to override).")
        return result.exit_code

    embed = build_embed(result)

    if args.dry_run:
        print("=== Embed (dry-run, would POST) ===")
        print(json.dumps(embed, indent=2))
        return result.exit_code

    conf = load_relay_conf()
    relay_url = conf.get("RELAY_URL", "")
    auth_secret = conf.get("AUTH_SECRET", "")
    if not relay_url or not auth_secret:
        print("ERROR: /etc/ktp/discord-relay.conf missing RELAY_URL or AUTH_SECRET", file=sys.stderr)
        return 2

    ok, resp = post_to_discord(embed, args.channel, relay_url, auth_secret)
    if ok:
        print(f"Posted to Discord ({result.overall.upper()}).")
        return result.exit_code
    else:
        print(f"Discord POST failed: {resp}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
