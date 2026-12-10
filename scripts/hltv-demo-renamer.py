#!/usr/bin/env python3
"""
KTP HLTV Demo Renamer

Watches each game host's amxx log for `[KTP HLTV] MATCH_WINDOW_OPEN` /
`MATCH_WINDOW_CLOSE` lines emitted by KTPHLTVRecorder v1.7.0+. On each closed
match window, scans the data server's HLTV demos directory for `auto_*-*.dem`
files whose mtime falls inside the window and renames them to the canonical
format the existing `ktp-organize-hltv-demos.sh` recognizes:

    <matchtype>_<match_id>-<UPPER_FRIENDLY>(_h1|_h2)?-<hltv_ts>-<map>.dem

Multi-segment matches (HLTV source-reconnect mid-match) are preserved as
`_part2`, `_part3` ... appended before the `.dem` extension.

Service runs on the data server (<DATA_SERVER_IP>) as root.

Pipeline order (cron):
  1. THIS SERVICE (continuous) — renames auto-*.dem → canonical
  2. ktp-organize-hltv-demos.sh @ 04:00 ET — sorts canonical → demos/<F>/<T>/
  3. ktp-demo-cleanup-auto.sh   every 30 min — sweeps unmatched auto-*.dem >6h
     (skips while this service is not active — 2026-07-07 interlock)
  4. ktp-demo-retention.sh      @ 04:30 ET — per-tier age retention

Config: /etc/ktp/hltv-demo-renamer.conf  (KEY=value, sourced as env)
State:  /var/lib/hltv-demo-renamer/state.json
Logs:   journalctl -u hltv-demo-renamer
"""

import json
import logging
import os
import re
import signal
import socket
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import paramiko
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ktp_fleet_topology import GAME_HOSTS as _TOPOLOGY, GAME_USER  # noqa: E402
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Demos directory on the data server — same one ktp-organize-hltv-demos.sh
# operates on. Auto-* files arrive here, get renamed in place.
DEMOS_DIR = Path("/home/hltvserver/hlds/dod")

# Where we persist tail offsets + open windows across restarts.
STATE_DIR = Path("/var/lib/hltv-demo-renamer")
STATE_FILE = STATE_DIR / "state.json"

# How often the main loop polls each host for new log content.
POLL_INTERVAL_SEC = 30

# paramiko's connect/banner/auth timeouts cover the handshake ONLY. Past it a
# half-open TCP connection blocks the single-threaded poll loop forever at ~0
# CPU, which is how 2026-08-25/26 lost every demo while the unit read active.
SSH_KEEPALIVE_SEC = 30
SFTP_OP_TIMEOUT_SEC = 60
# How far back a retained offset is still walked after an outage. Past that the
# day is let go, loudly, rather than walked for ever.
CATCHUP_MAX_DAYS = 31

# systemd kills and restarts us if a heartbeat is missed; the loop must beat
# faster than WatchdogSec or a slow-but-healthy poll gets killed.
WATCHDOG_ENABLED = bool(os.environ.get("NOTIFY_SOCKET"))

# Match windows older than this without a CLOSE are abandoned (server crash,
# plugin reload mid-match, etc.). 4 hours covers OT + tech pauses + extra
# slack; an abandoned window flushes only the recording live at its open.
WINDOW_ABANDON_AGE_SEC = 4 * 3600

# How far back from CLOSE event to look for matching auto-* files. Keep
# generous to absorb mtime/clock skew + HLTV's 60s delay buffer.
MTIME_WINDOW_PAD_BEFORE_SEC = 90
MTIME_WINDOW_PAD_AFTER_SEC = 90

# Fleet topology comes from code rather than config so a typo can't silently
# mis-route renames; the keys must match the /demos/ directory tree.
GAME_HOSTS: Dict[str, Dict] = {
    h.alias: {"ip": h.ip, "user": GAME_USER, "ports": list(h.ports)}
    for h in _TOPOLOGY
}

# HLTV port → UPPER_FRIENDLY (must match existing /demos/ directory tree).
HLTV_PORT_BASE_TO_REGION = {
    27020: "ATL",
    27025: "DAL",
    27030: "DEN",
    27035: "NY",
    27040: "CHI",
}


def hltv_port_to_friendly(hltv_port: int) -> Optional[str]:
    """Map an HLTV port (27020-27044) to its UPPER fleet alias (ATL1..CHI5).

    Returns None for ports outside the fleet — caller should warn + skip.
    """
    for base, region in HLTV_PORT_BASE_TO_REGION.items():
        if base <= hltv_port < base + 5:
            return f"{region}{hltv_port - base + 1}"
    return None


# Every fleet alias, for recognising a match id that already carries one.
KNOWN_FRIENDLIES = frozenset(
    f"{region}{i}" for region in HLTV_PORT_BASE_TO_REGION.values() for i in range(1, 6)
)


def match_id_friendly_suffix(match_id: str) -> Optional[str]:
    """The fleet alias a match id ends in (`...-ATL1` -> `ATL1`), or None."""
    tail = match_id.rsplit("-", 1)[-1] if "-" in match_id else ""
    return tail if tail.upper() in KNOWN_FRIENDLIES else None


# ---------------------------------------------------------------------------
# Log line parsing
# ---------------------------------------------------------------------------

# AMXX log_amx() format:
#   L 04/29/2026 - 21:50:57: [KTPHLTVRecorder.amxx] [KTP HLTV] MATCH_WINDOW_OPEN ...
#
# Anchored on the timestamp and the plugin's own prefix: the marker text alone can
# appear inside another plugin's line (chat, a player name) and forge a window.
_RE_WINDOW_LINE = re.compile(
    r"^L \d{2}/\d{2}/\d{4} - \d{2}:\d{2}:\d{2}: \[KTPHLTVRecorder\.amxx\] "
    r"\[KTP HLTV\] MATCH_WINDOW_(?P<kind>OPEN|CLOSE)\s+(?P<kv>.+?)\s*$"
)
_RE_KV = re.compile(r"(\w+)=(\S+)")

# These fields become part of a filename, so nothing that could leave DEMOS_DIR.
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9._-]+$")
_FILENAME_FIELDS = ("match_id", "match_type", "map", "half")


def parse_window_line(line: str) -> Optional[Tuple[str, Dict[str, str]]]:
    """Parse a MATCH_WINDOW_OPEN/CLOSE line.

    Returns (kind, kv_dict) where kind is "open" or "close", or None if the
    line is unrelated, not the plugin's own, or carries an unsafe field value.
    """
    m = _RE_WINDOW_LINE.match(line)
    if m is None:
        return None
    kv = dict(_RE_KV.findall(m.group("kv")))
    bad = [k for k in _FILENAME_FIELDS if k in kv and not _SAFE_VALUE.match(kv[k])]
    if bad:
        logging.warning("Window line rejected: unsafe %s value(s)", ",".join(bad))
        return None
    return (m.group("kind").lower(), kv)


# Source filename produced by HLTV when cfg has `record auto_<friendly>`.
# HLTV appends `-<YYMMDDHHMM>-<map>` automatically on each source-rotate.
# Confirmed 2026-04-29 against production v1.6.0 log: HLTV's auto-suffix
# behavior preserves the configured basename verbatim.
_RE_AUTO_DEMO = re.compile(
    r"^auto_(?P<friendly>[a-zA-Z0-9]+)-(?P<hltv_ts>\d{10})-(?P<map>.+)\.dem$"
)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

@dataclass
class OpenWindow:
    hltv_port: int
    match_id: str
    half: str           # "h1" / "h2" / "ot1" / etc.
    match_type: str     # "ktp" / "scrim" / "12man" / "draft" (lowercase)
    map: str
    open_unix: int
    close_unix: Optional[int] = None  # set on CLOSE event
    # Bug 1 fix: if HLTV is still writing to the candidate auto-*.dem at the
    # moment we'd rename, we defer the rename until either (a) a newer auto-*
    # appears for this friendly (HLTV rotated → safe to rename), or (b) the
    # window is abandoned (4h timeout → flush as combined / unlabeled).
    # `deferred_candidates` stashes the BASENAMES we identified at defer time,
    # since by the time HLTV rotates the candidate's mtime has crawled past
    # our original window and a fresh mtime-based scan would miss them.
    deferred: bool = False
    deferred_candidates: List[str] = field(default_factory=list)
    # No CLOSE ever arrived, so close_unix is a bound we inferred, not one the plugin sent.
    orphaned: bool = False

    def key(self) -> Tuple[int, str, str]:
        return (self.hltv_port, self.match_id, self.half)


@dataclass
class State:
    # Per-(host, port, date) byte offset into that day's L<YYYYMMDD>.log
    log_offsets: Dict[str, int] = field(default_factory=dict)
    # Open windows awaiting CLOSE
    open_windows: List[OpenWindow] = field(default_factory=list)
    # Region -> unix time of the last SSH poll that got all the way through that
    # host's ports. Liveness is NOT the same as reading: the loop can iterate
    # happily while every SSH session fails, which rewrites state.json on
    # schedule and so looks healthy to a watchdog, an mtime check, and the
    # cleanup interlock alike -- while no match window is ever seen.
    last_read_ok: Dict[str, int] = field(default_factory=dict)

    @classmethod
    def load(cls) -> "State":
        if not STATE_FILE.exists():
            return cls()
        try:
            data = json.loads(STATE_FILE.read_text())
            # Filter to known dataclass fields. Defends against schema drift
            # in either direction: a state.json from a future build with extra
            # keys won't TypeError on `OpenWindow(**w)`; a state.json from a
            # past build missing new fields uses dataclass defaults.
            known = {f.name for f in OpenWindow.__dataclass_fields__.values()}
            return cls(
                log_offsets=data.get("log_offsets", {}),
                last_read_ok=data.get("last_read_ok", {}),
                open_windows=[
                    OpenWindow(**{k: v for k, v in w.items() if k in known})
                    for w in data.get("open_windows", [])
                ],
            )
        except Exception as e:
            logging.error("State load failed (%s) — starting clean", e)
            return cls()

    def oldest_unread_log(self) -> Optional[str]:
        today = datetime.now().strftime("%Y%m%d")
        old = [k.rsplit("/", 1)[-1] for k in self.log_offsets]
        old = [d for d in old if d < today]
        return min(old) if old else None

    def save(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "log_offsets": self.log_offsets,
            "last_read_ok": self.last_read_ok,
            # The cleanup interlock checks every region here, so a region that has
            # never been read counts as stale rather than as absent from the check.
            "expected_regions": sorted(GAME_HOSTS),
            # A past day not drained yet: its unrenamed demos may still be on
            # disk, so the cleanup sweep holds while this is set.
            "oldest_unread_log": self.oldest_unread_log(),
            "open_windows": [asdict(w) for w in self.open_windows],
        }, indent=2))
        tmp.replace(STATE_FILE)


# ---------------------------------------------------------------------------
# SSH log tailer
# ---------------------------------------------------------------------------

def sd_notify(payload: str) -> None:
    """Best-effort sd_notify. No-op outside systemd; never raises."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    try:
        if addr.startswith("@"):  # abstract namespace
            addr = chr(0) + addr[1:]  # abstract socket
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(addr)
            sock.sendall(payload.encode("utf-8"))
    except Exception:
        pass


class HostTailer:
    """Maintains a paramiko SSHClient + SFTP session per game host.

    Reconnects on disconnect. Reads new bytes from each instance's current-day
    amxx log starting at the persisted offset.
    """

    def __init__(self, region: str, ip: str, user: str, ports: List[int]):
        self.region = region
        self.ip = ip
        self.user = user
        self.ports = ports
        self._ssh: Optional[paramiko.SSHClient] = None
        self._sftp: Optional[paramiko.SFTPClient] = None

    def _connect(self) -> None:
        if self._ssh is not None:
            return
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(pinned_host_key_policy())
        # SSH key auth via root's id_ed25519 (set up alongside hltv-restart-all.sh).
        client.connect(
            self.ip,
            username=self.user,
            timeout=10,
            banner_timeout=10,
            auth_timeout=10,
            look_for_keys=True,
            allow_agent=False,
        )
        self._ssh = client
        transport = client.get_transport()
        if transport is not None:
            # Without this a dead peer is never noticed: the reader just waits.
            transport.set_keepalive(SSH_KEEPALIVE_SEC)
        self._sftp = client.open_sftp()
        chan = self._sftp.get_channel()
        if chan is not None:
            chan.settimeout(SFTP_OP_TIMEOUT_SEC)
        logging.info("[%s] SSH connected", self.region)

    def _disconnect(self) -> None:
        for obj_name in ("_sftp", "_ssh"):
            obj = getattr(self, obj_name, None)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
                setattr(self, obj_name, None)

    def _log_path(self, port: int, date: str) -> str:
        # AMXX rotates daily on the game server's local date (ET), and the data
        # server's local date is also ET.
        return f"/home/{self.user}/dod-{port}/serverfiles/dod/addons/ktpamx/logs/L{date}.log"

    def _offset_key(self, port: int, date: str) -> str:
        return f"{self.region}/{port}/{date}"

    def _read_file(self, port: int, path: str, key: str, state: State,
                   out: List[str], final: bool = False) -> Optional[bool]:
        """Append new MATCH_WINDOW lines from one log file to `out`.

        Returns True when the file was read to its last complete line (or is
        absent), False when there was nothing new, None when the session failed
        and has been dropped. A `final` file is no longer written to, so a
        trailing partial line is consumed instead of waited on.
        """
        try:
            stat = self._sftp.stat(path)  # type: ignore[union-attr]
        except socket.timeout:
            # Must precede the IOError clause: socket.timeout subclasses
            # OSError, so the handler below would file a wedged session as
            # "log absent" and skip the port forever.
            logging.warning("[%s/%d] SFTP stat timed out — dropping session",
                            self.region, port)
            self._disconnect()
            return None
        except FileNotFoundError:
            # Log doesn't exist yet (server not started today, or no plugin
            # output yet). Skip silently — next poll will pick it up.
            # paramiko maps SFTP_NO_SUCH_FILE to IOError(ENOENT), which
            # Python 3 constructs as FileNotFoundError, so this still covers
            # the benign case that the old broad IOError clause was for.
            return True
        except Exception as e:
            # Everything else means the session is suspect, and reusing it is
            # how a transient fault becomes permanent: _connect() returns
            # early while self._ssh is set, so a torn transport is never
            # replaced. A torn transport raises EOFError or SSHException,
            # NEITHER an OSError -- so these escaped the old clause entirely
            # -- while ConnectionResetError IS an OSError and would have been
            # filed as "log absent" and skipped silently.
            logging.warning("[%s/%d] stat failed: %s — dropping session",
                            self.region, port, e)
            self._disconnect()
            return None

        offset = state.log_offsets.get(key, 0)
        if offset > stat.st_size:
            # File rotated or truncated — start over.
            logging.info("[%s/%d] log truncated (offset=%d size=%d), resetting",
                         self.region, port, offset, stat.st_size)
            offset = 0
        if offset == stat.st_size:
            return True

        try:
            with self._sftp.open(path, "r") as f:  # type: ignore[union-attr]
                f.seek(offset)
                chunk = f.read(stat.st_size - offset)
        except socket.timeout:
            logging.warning("[%s/%d] SFTP read timed out — dropping session",
                            self.region, port)
            self._disconnect()
            return None
        except Exception as e:
            # Drop the session rather than reuse it: a torn transport
            # raises here and every later poll would reuse the corpse.
            logging.warning("[%s/%d] read failed: %s — dropping session",
                            self.region, port, e)
            self._disconnect()
            return None

        # Advance the offset only past the last COMPLETE line. The async
        # line-buffered writer can be mid-line at read time; consuming a
        # torn MATCH_WINDOW line parses wall_time=0 (open instantly
        # abandoned / close scans the 1970 epoch) and silently loses the
        # window's rename. The remainder re-reads next poll. Byte math on
        # the raw chunk — the persisted offset is a byte offset.
        raw = chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
        if final:
            consumed = len(raw)
        else:
            last_nl = raw.rfind(b"\n")
            if last_nl == -1:
                return False  # no complete line yet — don't advance the offset
            consumed = last_nl + 1
        text = raw[:consumed].decode("utf-8", errors="replace")
        state.log_offsets[key] = offset + consumed

        # Only retain MATCH_WINDOW lines; everything else is noise. Split on "\n"
        # alone: splitlines() also breaks on characters a player name can carry,
        # which would let a forged fragment pass the start-of-line anchor.
        for line in text.split("\n"):
            if "MATCH_WINDOW_" in line:
                out.append(line)
        return state.log_offsets[key] == stat.st_size

    def _dates_to_read(self, state: State, port: int, now: datetime,
                       floor: str) -> List[str]:
        today = now.strftime("%Y%m%d")
        prefix = f"{self.region}/{port}/"
        held = [k[len(prefix):] for k in state.log_offsets if k.startswith(prefix)]
        day = datetime.strptime(max(min(held + [today]), floor), "%Y%m%d")
        dates = []
        while day.strftime("%Y%m%d") <= today:
            dates.append(day.strftime("%Y%m%d"))
            day += timedelta(days=1)
        return dates

    def _prune_offsets(self, state: State, floor: str) -> None:
        """Let go of offsets nothing will read again: past the catch-up floor,
        malformed, or for a port this host no longer tails."""
        prefix = f"{self.region}/"
        ports = {str(p) for p in self.ports}
        for key in [k for k in state.log_offsets if k.startswith(prefix)]:
            parts = key.split("/")
            date = parts[-1]
            dated = len(date) == 8 and date.isdigit()
            if len(parts) == 3 and parts[1] in ports and dated and date >= floor:
                continue
            if dated and date < floor:
                logging.error("[%s] %s was never read and is past the %d-day catch-up; "
                              "its unrenamed demos are no longer held", self.region, key,
                              CATCHUP_MAX_DAYS)
            del state.log_offsets[key]

    def read_new_lines(self, state: State) -> List[str]:
        """Returns concatenated new lines from all this host's instance logs."""
        try:
            self._connect()
        except Exception as e:
            logging.warning("[%s] SSH connect failed: %s", self.region, e)
            self._disconnect()
            return []

        now = datetime.now()
        today = now.strftime("%Y%m%d")
        yesterday = (now - timedelta(days=1)).strftime("%Y%m%d")
        floor = (now - timedelta(days=CATCHUP_MAX_DAYS)).strftime("%Y%m%d")
        self._prune_offsets(state, floor)

        all_lines: List[str] = []
        for port in self.ports:
            # Walk every day from the oldest one not yet drained up to today. After
            # an outage that is several files, and a day with no offset yet is read
            # from its start; dropping days by age is how a recovery loses them.
            for date in self._dates_to_read(state, port, now, floor):
                key = self._offset_key(port, date)
                # Held before the read, so a failed read is retried next pass, not skipped.
                state.log_offsets.setdefault(key, 0)
                drained =self._read_file(port, self._log_path(port, date), key,
                                          state, all_lines, final=date < yesterday)
                if drained is None:
                    return all_lines
                if drained and date != today:
                    state.log_offsets.pop(key, None)

        # Reached only on a clean pass: every failure path above returns early.
        state.last_read_ok[self.region] = int(time.time())
        return all_lines


# ---------------------------------------------------------------------------
# Renamer
# ---------------------------------------------------------------------------

class Renamer:
    """Scans DEMOS_DIR for auto-* files matching a closed window, renames in place."""

    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run

    def rename_for_window(self, window: OpenWindow, *, force: bool = False,
                          live_at_open_only: bool = False) -> List[Tuple[Path, Path]]:
        """Returns list of (original, renamed) paths actually renamed.

        Bug 1 deferred-rename: if all candidate files are the latest auto-*
        for this friendly (i.e., HLTV may still be writing to one of them),
        defer the rename. Stashes basenames on `window.deferred_candidates`
        and sets `window.deferred=True`. Caller leaves the window in state;
        subsequent calls retry. When HLTV eventually rotates, a newer auto-*
        appears and the deferred candidates can be safely renamed.

        `force=True` flushes a deferred window unconditionally (used at
        abandon-time), naming with no half marker (combined / single-file
        match) since we know HLTV never rotated.

        `live_at_open_only=True` keeps just the recording that was live when the
        window opened (used for a window abandoned with nothing after it).
        """
        if window.close_unix is None:
            return []

        friendly = hltv_port_to_friendly(window.hltv_port)
        if friendly is None:
            logging.error("Unknown hltv_port %d — cannot derive friendly", window.hltv_port)
            return []

        all_friendly_auto = self._all_auto_for_friendly(friendly)

        # Two paths into this method:
        # (1) First-time rename — scan DEMOS_DIR by mtime against the window's
        #     [open-90s, close+90s] range to pick candidates.
        # (2) Retry of a previously-deferred window — use the stashed basenames
        #     since their mtimes have crawled past the original window while
        #     HLTV continued writing.
        flush_combined = False
        if window.deferred and window.deferred_candidates:
            candidates = [DEMOS_DIR / b for b in window.deferred_candidates
                          if (DEMOS_DIR / b).exists()]
            if not candidates:
                # Files vanished (manual cleanup, prior rename) — un-defer + drop.
                logging.warning("Deferred candidates gone: %s/%s/%s — dropping window",
                                friendly, window.match_id, window.half)
                window.deferred = False
                return []
            has_successor = self._has_successor_auto(window, all_friendly_auto)
            if not has_successor and not force:
                # Still no rotation evidence; keep waiting.
                return []
            # On force without successor → flush as combined-name (no half marker).
            flush_combined = force and not has_successor
        else:
            mtime_lo = window.open_unix - MTIME_WINDOW_PAD_BEFORE_SEC
            mtime_hi = window.close_unix + MTIME_WINDOW_PAD_AFTER_SEC
            candidates = [p for p, mt in all_friendly_auto if mtime_lo <= mt <= mtime_hi]
            if live_at_open_only and candidates:
                # Rotation is sequential, so the earliest last-write in range is the
                # recording live at open; anything later is idle play after the match.
                candidates = [min(candidates, key=lambda p: p.stat().st_mtime)]

            if not candidates:
                # No auto-* in our mtime range. Either genuine recording loss OR
                # HLTV-did-not-rotate-at-half-boundary case (data is in the
                # prior-half file, no separate file for us). Distinguish so the
                # log line is accurate — soak-verify can then differentiate
                # "demo missing" from "single-file match, data preserved".
                if self._sibling_demo_extends_into(window, friendly):
                    logging.info(
                        "Window %s/%s/%s: no separate auto-* file (HLTV did not rotate at half boundary; "
                        "demo data is included in the prior-half file — single-file match, no data loss)",
                        friendly, window.match_id, window.half,
                    )
                else:
                    logging.warning(
                        "Window %s/%s/%s closed but no matching auto-* files in mtime [%s, %s]",
                        friendly, window.match_id, window.half,
                        _fmt_ts(mtime_lo), _fmt_ts(mtime_hi),
                    )
                return []

            # Defer if all candidates are at-or-newer than every other auto-*
            # for this friendly — i.e., HLTV may still be writing to one of
            # them. The renamer would otherwise rename a file whose FD HLTV
            # holds open, and subsequent writes (from later halves) would land
            # under the renamed path, mislabeling later-half data as h1.
            if not force:
                latest_friendly_mtime = max(mt for _, mt in all_friendly_auto)
                candidate_max_mtime = max(c.stat().st_mtime for c in candidates)
                if candidate_max_mtime >= latest_friendly_mtime:
                    window.deferred = True
                    window.deferred_candidates = [c.name for c in candidates]
                    logging.info(
                        "Deferring rename: %s/%s/%s — candidate(s) are still the latest auto-* for %s "
                        "(HLTV may still be writing). Will retry on rotation or after %ds abandon timeout.",
                        friendly, window.match_id, window.half, friendly, WINDOW_ABANDON_AGE_SEC,
                    )
                    return []

        # A multi-candidate set can include the NEXT window's file: at half
        # close (= next half's open) the successor's just-created auto-* is
        # already growing inside our [open-pad, close+pad] scan range, and the
        # deferral stash then locks it to this window — flushing renames h2's
        # demo as ..._h1-..._part2.dem. By the time we reach here every
        # candidate is settled (non-latest, successor exists, or forced), so
        # the FINAL mtime tells ownership: last write well past OUR close =
        # a later window's file. Keep a sole candidate regardless — the
        # legitimate no-rotation single-file case extends past close by design.
        if len(candidates) > 1 or window.orphaned:
            settled = []
            for c in candidates:
                try:
                    if c.stat().st_mtime <= window.close_unix + MTIME_WINDOW_PAD_AFTER_SEC:
                        settled.append(c)
                except OSError:
                    continue  # vanished under us — drop
            # An orphan's bound is another match's OPEN, so even a sole candidate
            # running past it is that match's recording, not this one's.
            if (settled or window.orphaned) and len(settled) < len(candidates):
                dropped = [c.name for c in candidates if c not in settled]
                logging.info(
                    "Window %s/%s/%s: excluding %s (last write past close+%ds — belongs to a later window)",
                    friendly, window.match_id, window.half, dropped, MTIME_WINDOW_PAD_AFTER_SEC,
                )
                candidates = settled

        candidates.sort(key=lambda p: p.stat().st_mtime)

        renamed: List[Tuple[Path, Path]] = []
        for idx, src in enumerate(candidates):
            m = _RE_AUTO_DEMO.match(src.name)
            if m is None:
                continue
            hltv_ts = m.group("hltv_ts")
            map_name = m.group("map")
            target_name = self._build_target_name(window, friendly, hltv_ts, map_name,
                                                  segment=idx,
                                                  omit_half=flush_combined or window.orphaned)
            dst = DEMOS_DIR / target_name

            if dst.exists():
                logging.warning("Target exists, skipping: %s -> %s", src.name, dst.name)
                continue

            if self.dry_run:
                logging.info("[DRY] %s -> %s", src.name, dst.name)
                renamed.append((src, dst))
                continue

            try:
                src.rename(dst)
                logging.info("Renamed: %s -> %s", src.name, dst.name)
                renamed.append((src, dst))
            except OSError as e:
                logging.error("Rename failed: %s -> %s: %s", src.name, dst.name, e)

        # Successful processing — un-defer so caller drops the window.
        window.deferred = False
        window.deferred_candidates = []
        return renamed

    def _all_auto_for_friendly(self, friendly: str) -> List[Tuple[Path, float]]:
        """All current auto-*.dem files for `friendly` with their mtimes."""
        out: List[Tuple[Path, float]] = []
        for path in DEMOS_DIR.glob("auto_*-*.dem"):
            m = _RE_AUTO_DEMO.match(path.name)
            if not m or m.group("friendly").upper() != friendly.upper():
                continue
            try:
                out.append((path, path.stat().st_mtime))
            except FileNotFoundError:
                continue
        return out

    def _has_successor_auto(self, window: OpenWindow,
                            all_friendly_auto: List[Tuple[Path, float]]) -> bool:
        """True iff some auto-* file (other than our deferred candidates) has
        mtime newer than any deferred candidate — i.e., HLTV has rotated."""
        if not window.deferred_candidates:
            return False
        candidate_basenames = set(window.deferred_candidates)
        deferred_mtimes: List[float] = []
        for b in window.deferred_candidates:
            p = DEMOS_DIR / b
            try:
                deferred_mtimes.append(p.stat().st_mtime)
            except FileNotFoundError:
                continue
        if not deferred_mtimes:
            return True  # all candidates gone — treat as rotated (caller un-defers + drops)
        deferred_max = max(deferred_mtimes)
        return any(mt > deferred_max for path, mt in all_friendly_auto
                   if path.name not in candidate_basenames)

    def _sibling_demo_extends_into(self, window: OpenWindow, friendly: str) -> bool:
        """True iff a renamed sibling demo from this match (e.g. _h1-) exists
        with mtime falling inside our window's [open-pad, close+pad] range —
        indicates HLTV did not rotate at the half boundary and the data
        crossed into us via the still-open FD on the prior file.

        `match_type.lower()` mirrors `_build_target_name`'s defensive
        normalization. Without it, a stale or future plugin emitting mixed-case
        match_type (e.g., `KTP`) would skip detection because the rename writes
        lowercase but this glob would search uppercase.
        """
        pattern = f"{window.match_type.lower()}_{window.match_id}-{friendly.upper()}_*.dem"
        mtime_lo = window.open_unix - MTIME_WINDOW_PAD_BEFORE_SEC
        mtime_hi = window.close_unix + MTIME_WINDOW_PAD_AFTER_SEC
        for path in DEMOS_DIR.glob(pattern):
            try:
                mtime = path.stat().st_mtime
            except FileNotFoundError:
                continue
            if mtime_lo <= mtime <= mtime_hi:
                return True
        return False

    @staticmethod
    def _build_target_name(window: OpenWindow, friendly: str, hltv_ts: str,
                           map_name: str, segment: int, *, omit_half: bool = False) -> str:
        """Produce: <matchtype>_<match_id>(_h<n>)?-<hltv_ts>-<map>.dem
        with optional _partN suffix on additional segments (segment > 0).

        match_id is taken verbatim from the plugin's MATCH_WINDOW_OPEN line —
        whatever KTPMatchHandler emits is what the organizer + portal see.
        KTPMatchHandler.sma:1966,1971 formats match_id with the short hostname
        suffix already baked in (`<timestamp>-<shortHostname>` for standard
        matches; `1.3-<queueId>-<shortHostname>` for 1.3 community 12mans),
        because match_id is also a uniqueness primary key for HLStatsX,
        Discord embeds, and scoring. We do NOT append <FRIENDLY> when match_id
        already ends in ANY fleet alias — earlier renamer versions produced
        names like `scrim_1777594479-ATL4-ATL4_h1-...` which the organizer's
        regex (single-host) refused to recognize. Any alias, not just this
        host's: a pickup whose 2nd half moved servers (KTPMatchHandler
        0.10.200+) keeps its first server's match id, so its h2 is recorded on
        another host and must still land beside its h1 under that one name.

        `omit_half=True` produces the half-less form, used when force-flushing
        a deferred window at abandon time (HLTV never rotated; the file is a
        single-file whole-match recording, so labeling it `_h1` or `_h2` would
        be misleading). The organizer's `(_h[12])?` regex makes this optional
        marker — files without it still get organized.

        Defensive lowercase on match_type: the existing organizer's regex is
        `[a-z0-9]+` and rejects mixed-case (e.g., `ktpOT`). Plugin v1.7.0 emits
        lowercase, but a stale plugin or a future enum entry might not — keep
        the renamer hardened.
        """
        parts = [
            window.match_type.lower(),
            "_",
            window.match_id,
        ]
        # Append <FRIENDLY> only if match_id carries no fleet alias already.
        if friendly and match_id_friendly_suffix(window.match_id) is None:
            parts.extend(["-", friendly])
        # Organizer regex only matches `(_h[12])?` for the half marker. Any
        # other half value (ot1, ot2...) would BREAK the regex and the demo
        # would never auto-organize. Strip non-h1/h2 halves; OT rounds remain
        # distinguishable by the hltv_ts segment (each OT source-rotate gets
        # a fresh timestamp).
        if not omit_half and window.half in ("h1", "h2"):
            parts.extend(["_", window.half])
        parts.extend(["-", hltv_ts, "-", map_name])
        if segment > 0:
            parts.extend(["_part", str(segment + 1)])
        parts.append(".dem")
        return "".join(parts)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

class Service:
    def __init__(self, dry_run: bool = False):
        self.state = State.load()
        self.tailers = [
            HostTailer(region, info["ip"], info["user"], info["ports"])
            for region, info in GAME_HOSTS.items()
        ]
        self.renamer = Renamer(dry_run=dry_run)
        self._stop = False

        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)

    def _on_signal(self, signum, frame):
        logging.info("Signal %d received — shutting down", signum)
        self._stop = True

    def _ingest_lines(self, lines: List[str]) -> None:
        for line in lines:
            parsed = parse_window_line(line)
            if parsed is None:
                continue
            kind, kv = parsed
            try:
                hltv_port = int(kv.get("hltv_port", "0"))
                match_id = kv.get("match_id", "")
                half = kv.get("half", "")
                match_type = kv.get("match_type", "")
                map_name = kv.get("map", "")
                wall_time = int(kv.get("wall_time", "0"))
            except (ValueError, KeyError) as e:
                logging.warning("Malformed window line: %s (%s)", line, e)
                continue

            if not match_id or not hltv_port:
                logging.warning("Window line missing match_id/hltv_port: %s", line)
                continue

            if kind == "open":
                # Bug 3 idempotency: if a window with the EXACT same key
                # (port + match_id + half) is already open, this is a duplicate
                # OPEN — most often KTPMatchHandler's `ktp_match_start` forward
                # firing twice (genuine double-fire confirmed via wall_time
                # diffs in the 2026-05-03 logs). Suppress auto-close + replace
                # silently. Without this, the auto-close loop below would emit
                # a misleading "Auto-closing prior half: h1" line every time.
                dup = any(
                    w.key() == (hltv_port, match_id, half)
                    and w.close_unix is None
                    for w in self.state.open_windows
                )
                if dup:
                    logging.info("Duplicate OPEN ignored (idempotent): port=%d match=%s half=%s",
                                 hltv_port, match_id, half)
                    continue

                # CLOSE fires only at match end, so a cancelled or force-reset
                # match leaves its window open; the next match on this port bounds it.
                for w in self.state.open_windows:
                    if (w.hltv_port == hltv_port
                            and w.match_id != match_id
                            and w.close_unix is None):
                        w.close_unix = wall_time
                        w.orphaned = True
                        logging.warning("Orphaned window: port=%d match=%s half=%s never closed "
                                        "— bounded by OPEN of %s",
                                        w.hltv_port, w.match_id, w.half, match_id)

                # KTPMatchHandler fires ktp_match_start once per half (h1, h2,
                # ot1...). MATCH_WINDOW_CLOSE only fires once per whole match
                # at MATCH_END. So when h2 OPEN arrives, h1's window is still
                # open — close it now using THIS event's wall_time, so h1's
                # mtime-bound doesn't bleed into h2's demo files.
                #
                # Bug 3 fix: only auto-close DIFFERENT halves. Without the
                # `w.half != half` guard, a duplicate-half OPEN (caught above
                # but kept here as defense in depth) would auto-close the
                # prior entry and emit a misleading log line.
                for w in self.state.open_windows:
                    if (w.hltv_port == hltv_port
                            and w.match_id == match_id
                            and w.half != half
                            and w.close_unix is None):
                        w.close_unix = wall_time
                        logging.info("Auto-closing prior half: port=%d match=%s half=%s",
                                     w.hltv_port, w.match_id, w.half)

                # Drop any pre-existing CLOSED window with the exact same key
                # (rare: plugin restart with re-emitted OPEN, or a stale
                # closed-pending-rename entry from a prior bug). Open same-key
                # entries already short-circuit via the duplicate guard above.
                self.state.open_windows = [
                    w for w in self.state.open_windows
                    if w.key() != (hltv_port, match_id, half)
                ]

                self.state.open_windows.append(OpenWindow(
                    hltv_port=hltv_port, match_id=match_id, half=half,
                    match_type=match_type, map=map_name, open_unix=wall_time,
                ))
                logging.info("OPEN  %s match=%s half=%s type=%s map=%s",
                             hltv_port, match_id, half, match_type, map_name)
            else:
                # CLOSE: close the last still-open window for (port, match_id).
                # Auto-close logic above ensures only one is open at CLOSE time.
                closed_count = 0
                for w in self.state.open_windows:
                    if (w.hltv_port == hltv_port
                            and w.match_id == match_id
                            and w.close_unix is None):
                        w.close_unix = wall_time
                        closed_count += 1
                logging.info("CLOSE %s match=%s (closed %d half-window%s)",
                             hltv_port, match_id, closed_count,
                             "" if closed_count == 1 else "s")

    def _process_closed_windows(self) -> None:
        """Run the renamer for any closed windows; remove successful renames from state.

        Deferred windows (Bug 1 fix): kept in state across poll cycles until
        either HLTV rotates (rename_for_window flushes them) or the abandon
        timeout expires, at which point we force-flush as a combined-name
        single-file recording.
        """
        still_open: List[OpenWindow] = []
        now = int(time.time())
        for w in self.state.open_windows:
            if w.close_unix is None:
                if now - w.open_unix > WINDOW_ABANDON_AGE_SEC:
                    logging.warning("Abandoning stale window: port=%d match=%s half=%s age=%ds "
                                    "— flushing the recording live at its open",
                                    w.hltv_port, w.match_id, w.half, now - w.open_unix)
                    w.close_unix = now
                    w.orphaned = True
                    self.renamer.rename_for_window(w, force=True, live_at_open_only=True)
                else:
                    still_open.append(w)
                continue

            close_age = now - w.close_unix
            if w.deferred and close_age > WINDOW_ABANDON_AGE_SEC:
                # Deferred too long — HLTV never rotated. Flush as combined-name.
                logging.warning(
                    "Deferred-rename abandon: port=%d match=%s half=%s close_age=%ds — forcing combined flush",
                    w.hltv_port, w.match_id, w.half, close_age,
                )
                self.renamer.rename_for_window(w, force=True)
                # Drop after force-flush regardless of outcome.
                continue

            self.renamer.rename_for_window(w)
            if w.deferred:
                # Still waiting on HLTV rotation — keep in state for next poll.
                still_open.append(w)
            # Otherwise rename succeeded (or no-op) — drop from state.
        self.state.open_windows = still_open

    def run(self) -> None:
        logging.info("hltv-demo-renamer starting (dry_run=%s)", self.renamer.dry_run)
        logging.info("Tailing %d game hosts × %d ports each (24 active instances)",
                     len(self.tailers), 5)
        sd_notify("READY=1")
        if WATCHDOG_ENABLED:
            logging.info("systemd watchdog active — heartbeat once per poll cycle")
        while not self._stop:
            try:
                for tailer in self.tailers:
                    if self._stop:
                        break
                    lines = tailer.read_new_lines(self.state)
                    if lines:
                        self._ingest_lines(lines)
                self._process_closed_windows()
                self.state.save()
            except Exception as e:
                logging.exception("Main loop iteration failed: %s", e)

            # Beat AFTER the poll, outside the try: an iteration that raised
            # still completed, but one wedged inside a tailer never gets here
            # and systemd kills us at WatchdogSec instead of hanging for days.
            sd_notify("WATCHDOG=1")

            for _ in range(POLL_INTERVAL_SEC):
                if self._stop:
                    break
                time.sleep(1)
        sd_notify("STOPPING=1")
        logging.info("Shutdown complete")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fmt_ts(unix: int) -> str:
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M:%S")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    dry_run = "--dry-run" in sys.argv
    Service(dry_run=dry_run).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
