#!/usr/bin/env python3
"""Apply or revert one sys_ticrate A/B arm on one game instance.

    python scripts/tick-ab-arm.py --host denver --port 27015 --arm 667            # dry run
    python scripts/tick-ab-arm.py --host denver --port 27015 --arm 667 --apply
    python scripts/tick-ab-arm.py --host denver --port 27015 --arm 1500 --apply   # revert

The arm lives in the instance's own serverfiles/dod/configs/ab_local.cfg. dodserver.cfg
sets `sys_ticrate 1500` and then execs that file, and every changelevel re-execs both, so
a line there holds from the next map change onward; an rcon set would be discarded at the
first one. The file is per instance and is never under distribute/.

  --arm 667   the control file plus one inserted `sys_ticrate 667` line
  --arm 1500  that line removed again; the result must md5 back to the control bytes

The edit is proven, not assumed: removing the inserted line from the new bytes must give
the old bytes exactly, the line ending is the file's own (CRLF or LF, never mixed), and the
control side must match --base-md5. Nothing else in the file may change.

Refuses, writing nothing, when:
  * a match is open on the endpoint (an ended_at IS NULL row in ktp_ac_match_index that
    started less than 8 h ago, read through ktp_mysql_ro's SELECT-only login). An older open
    row is an orphan the AC API itself ignores; it is counted in the ledger, not refused on,
  * the rcon read of sv_unlag_estimator or sys_ticrate fails, or the estimator is not 0
    (a failed read is never taken as 0),
  * the file's estimator line is not `sv_unlag_estimator 0`, or the file is in neither arm,
  * dodserver.cfg does not set sys_ticrate 1500 before `exec configs/ab_local.cfg`,
  * it is 02:45-03:15 ET, around the nightly restart.

Only cvar READS go over rcon. The rcon password comes from the instance's dodserver.cfg at
run time and is never printed; SSH comes from ktp_hosts.py (in KTP_HOSTS_DIR, default the
directory above this checkout). A backup of the current file goes to ~/tick-ab-backups/ on the
game host, outside the game tree, before the write.

Prints a LEDGER line for the board and NEIN-DEPLOY.md, on a dry run too.

Exit codes: 0 done, would do, or already in that arm. 1 refused by a gate. 2 could not
look (SSH, rcon, MySQL proof, or a failed write that was rolled back).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import re
import shlex
import socket
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ktp_exit_codes import COULD_NOT_LOOK, FINDING, OK  # noqa: E402
from ktp_fleet_topology import GAME_HOSTS, host as topology_host  # noqa: E402
import ktp_hosts_connect  # noqa: E402
import ktp_mysql_ro  # noqa: E402
from ktp_script_freshness import require_current  # noqa: E402

CONTROL_MD5 = "50bd9b69603f0f7d6d6c06c749eeb316"
ARMS = ("1500", "667")
TREATED = "667"
CFG_REL = "serverfiles/dod/configs/ab_local.cfg"
DODSERVER_REL = "serverfiles/dod/dodserver.cfg"
EXEC_LINE = "exec configs/ab_local.cfg"
BACKUP_DIR = "tick-ab-backups"
TMP_SUFFIX = ".tick-ab-tmp"
# Writes go before 02:45 so the 03:00 nightly starts the instance on the new value.
WINDOW_ET = ((2, 45), (3, 15))
# KTPAntiCheat MatchEndpoints.CurrentMatchMaxAgeHours: /api/match/current and the orphan sweep
# both treat an open row this old as leaked, and the 43 pre-sweep orphans are never closed.
OPEN_MATCH_MAX_AGE_HOURS = 8


class Refused(Exception):
    """A gate said no. Exit 1."""


class CouldNotLook(Exception):
    """No verdict was possible. Exit 2."""


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


# ------------------------------------------------------------------ the file

def eol_of(data: bytes) -> bytes:
    lf = data.count(b"\n")
    crlf = data.count(b"\r\n")
    if data.count(b"\r") != crlf:
        raise Refused("ab_local.cfg has a bare CR; not editing a file whose line ends are unclear")
    if lf == 0:
        raise Refused("ab_local.cfg has no line end at all; cannot tell CRLF from LF")
    if crlf == lf:
        return b"\r\n"
    if crlf == 0:
        return b"\n"
    raise Refused(f"ab_local.cfg mixes line ends ({crlf} CRLF, {lf - crlf} LF)")


def _setting_lines(text: str, cvar: str) -> list[str]:
    """Non-comment lines that set `cvar`, tokenised loosely the way the engine reads them."""
    out = []
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if line.split(None, 1)[:1] == [cvar]:
            out.append(line)
    return out


def _value(line: str) -> str:
    parts = line.split(None, 1)
    return parts[1].strip().strip('"').strip() if len(parts) > 1 else ""


@dataclass
class FileState:
    arm: str            # "1500" (control) or "667"
    eol: bytes
    estimator: str


def classify(data: bytes) -> FileState:
    eol = eol_of(data)
    text = data.decode("utf-8", errors="strict")
    est = _setting_lines(text, "sv_unlag_estimator")
    if len(est) != 1 or _value(est[0]) != "0":
        raise Refused(f"ab_local.cfg estimator lines are {est!r}; the tick A/B needs exactly "
                      "`sv_unlag_estimator 0` (it never shares an instance with an armed estimator)")
    tick = _setting_lines(text, "sys_ticrate")
    if not tick:
        return FileState("1500", eol, "0")
    if len(tick) == 1 and tick[0] == f"sys_ticrate {TREATED}":
        return FileState(TREATED, eol, "0")
    raise Refused(f"ab_local.cfg carries sys_ticrate lines {tick!r}, which is neither arm")


def insert_arm(old: bytes, eol: bytes) -> bytes:
    """`old` with one `sys_ticrate 667` line after its last complete line."""
    cut = old.rfind(b"\n") + 1
    return old[:cut] + f"sys_ticrate {TREATED}".encode() + eol + old[cut:]


def remove_arm(armed: bytes) -> bytes:
    line = re.compile(rb"(?m)^sys_ticrate " + TREATED.encode() + rb"\r?\n")
    found = line.findall(armed)
    if len(found) != 1:
        raise Refused(f"expected one whole `sys_ticrate {TREATED}` line to remove, found {len(found)}")
    return line.sub(b"", armed, count=1)


def prove_single_line_insertion(control: bytes, armed: bytes, eol: bytes) -> None:
    """Raise unless `armed` is `control` plus exactly one `sys_ticrate 667` line."""
    want = f"sys_ticrate {TREATED}".encode() + eol
    if len(armed) != len(control) + len(want):
        raise Refused("edit is not a one-line insertion (length)")
    for i in range(len(control) + 1):
        if control[:i] == armed[:i] and armed[i:i + len(want)] == want \
                and armed[i + len(want):] == control[i:]:
            if i and control[i - 1:i] != b"\n":
                continue
            return
    raise Refused("edit is not a pure one-line insertion; refusing to write it")


@dataclass
class Plan:
    before: bytes
    after: bytes
    state: FileState

    @property
    def noop(self) -> bool:
        return self.before == self.after


def plan_edit(current: bytes, arm: str, base_md5: str) -> Plan:
    state = classify(current)
    if state.arm == arm:
        return Plan(current, current, state)
    if arm == TREATED:
        if md5(current) != base_md5:
            raise Refused(f"control file md5 is {md5(current)}, not the pinned {base_md5}; "
                          "re-derive the control before arming")
        after = insert_arm(current, state.eol)
        prove_single_line_insertion(current, after, state.eol)
    else:
        after = remove_arm(current)
        prove_single_line_insertion(after, current, state.eol)
        if md5(after) != base_md5:
            raise Refused(f"removing the arm line gives md5 {md5(after)}, not the pinned "
                          f"{base_md5}; something else in the file changed while armed")
    if classify(after).arm != arm:
        raise Refused("the planned bytes do not classify as the requested arm")
    return Plan(current, after, state)


def check_dodserver_order(text: str) -> None:
    """The arm only persists if ab_local.cfg is exec'd after the fleet's sys_ticrate 1500."""
    tick_at, exec_at, tick_val = None, None, None
    for i, raw in enumerate(text.splitlines()):
        line = raw.split("//", 1)[0].strip()
        if line.split(None, 1)[:1] == ["sys_ticrate"]:
            tick_at, tick_val = i, _value(line)
        elif line == EXEC_LINE:
            exec_at = i
    if exec_at is None:
        raise Refused(f"dodserver.cfg has no `{EXEC_LINE}`, so an arm would never load")
    if tick_val != "1500":
        raise Refused(f"dodserver.cfg sets sys_ticrate {tick_val!r}, not 1500; the A/B baseline moved")
    if tick_at > exec_at:
        raise Refused("dodserver.cfg sets sys_ticrate AFTER exec'ing ab_local.cfg, which would "
                      "override the arm on every map change")


def rcon_password_from(text: str) -> str:
    lines = _setting_lines(text, "rcon_password")
    pw = _value(lines[-1]) if lines else ""
    if not pw:
        raise CouldNotLook("dodserver.cfg carries no rcon_password, so the live cvars cannot be read")
    return pw


# ------------------------------------------------------------------ rcon (reads only)

_PREFIX = b"\xff\xff\xff\xff"
READ_ONLY_CVARS = ("sv_unlag_estimator", "sys_ticrate")


def parse_challenge(reply: bytes) -> str:
    # The reply ends `<number>\n\0`; a split() takes the NUL and sends an empty challenge.
    m = re.search(r"challenge rcon (\d+)", reply.replace(b"\x00", b"").decode("latin-1"))
    if not m:
        raise CouldNotLook(f"no rcon challenge in reply {reply[:60]!r}")
    return m.group(1)


def parse_cvar(reply: bytes, cvar: str) -> str:
    text = reply.replace(b"\x00", b"").decode("latin-1")
    m = re.search(r'"%s" is "([^"]*)"' % re.escape(cvar), text)
    if not m:
        raise CouldNotLook(f"rcon read of {cvar} did not answer with its value "
                           f"({text.strip()[:60]!r}); not reading that as 0")
    return m.group(1)


def rcon_read(ip: str, port: int, password: str, cvar: str, timeout: float = 3.0) -> str:
    if cvar not in READ_ONLY_CVARS:
        raise ValueError(f"{cvar} is not on the read list; this tool never sets anything by rcon")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(_PREFIX + b"challenge rcon\n", (ip, port))
        challenge = parse_challenge(s.recvfrom(4096)[0])
        s.sendto(_PREFIX + f'rcon {challenge} "{password}" {cvar}\n'.encode("latin-1"), (ip, port))
        return parse_cvar(s.recvfrom(4096)[0], cvar)
    except OSError as exc:
        raise CouldNotLook(f"rcon read of {cvar} on {ip}:{port} failed ({type(exc).__name__})")
    finally:
        s.close()


# ------------------------------------------------------------------ live-match gate

def open_match_rows(exec_: ktp_mysql_ro.Exec, endpoint: str,
                    now: float) -> tuple[list[str], list[str]]:
    """(live, stale) open ktp_ac_match_index rows for the endpoint. Fails closed on any unclear answer."""
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}:\d{4,5}", endpoint):
        raise CouldNotLook(f"bad endpoint {endpoint!r}")
    out, err, _ = exec_(ktp_mysql_ro.PROOF_CMD, None)
    problems = ktp_mysql_ro.proof_problems(out + "\n" + err)
    if problems:
        raise CouldNotLook("MySQL read-only proof failed: " + "; ".join(problems))
    sql = ("SET SESSION max_execution_time=10000;\n"
           "SELECT match_id, started_at, match_type FROM ktp_ac_match_index "
           f"WHERE server_endpoint = '{endpoint}' AND ended_at IS NULL;\n")
    rows = _query(exec_, sql, ["match_id", "started_at", "match_type"])
    # A host with no row ever would mean the endpoint spelling here is not the one recorded,
    # and every gate on it would pass on an empty set.
    ip = endpoint.split(":")[0]
    seen = _query(exec_, "SET SESSION max_execution_time=10000;\n"
                  "SELECT COUNT(*) AS host_rows FROM ktp_ac_match_index "
                  f"WHERE server_endpoint LIKE '{ip}:%';\n", ["host_rows"])
    if len(seen) != 1 or not seen[0].strip().isdigit() or int(seen[0]) == 0:
        raise CouldNotLook(f"ktp_ac_match_index holds no row for {ip}:*, so the endpoint format "
                           "this gate matches on is unproven; not reading that as no match")
    return split_stale(rows, now)


def split_stale(rows: list[str], now: float) -> tuple[list[str], list[str]]:
    """Live means started_at (UTC) is strictly after now - 8 h, as /api/match/current filters.

    An unparseable started_at counts as live, so a surprise in the column refuses."""
    cutoff = datetime.fromtimestamp(now, timezone.utc).replace(tzinfo=None) \
        - timedelta(hours=OPEN_MATCH_MAX_AGE_HOURS)
    live, stale = [], []
    for row in rows:
        cols = row.split("\t")
        try:
            started = datetime.strptime(cols[1].strip(), "%Y-%m-%d %H:%M:%S")
        except (IndexError, ValueError):
            live.append(row)
            continue
        (live if started > cutoff else stale).append(row)
    return live, stale


def _query(exec_: ktp_mysql_ro.Exec, sql: str, header: list[str]) -> list[str]:
    out, err, rc = exec_(ktp_mysql_ro.QUERY_CMD, sql)
    lines = [ln for ln in out.replace("\r", "").split("\n") if ln.strip()]
    # The header row is the positive control: an empty answer from a broken pipe has none.
    if rc != 0 or not lines or lines[0].split("\t") != header:
        raise CouldNotLook(f"match-index query gave no usable answer (exit {rc}, "
                           f"{(err or out).strip()[:120]!r}); not reading that as no match")
    return lines[1:]


# ------------------------------------------------------------------ the game host

class GameHostIO:
    """The SSH operations this tool performs on a game host, over a ktp_hosts connection."""

    def __init__(self, client):
        self.client = client
        self.sftp = client.open_sftp()
        self.home = self.sftp.normalize(".")

    def path(self, rel: str) -> str:
        return f"{self.home}/{rel}"

    def read(self, rel: str) -> bytes:
        with self.sftp.open(self.path(rel), "rb") as fh:
            return fh.read()

    def run(self, cmd: str) -> tuple[str, int]:
        _i, o, e = self.client.exec_command(cmd, timeout=60)
        out = o.read().decode("utf-8", "replace") + e.read().decode("utf-8", "replace")
        return out, o.channel.recv_exit_status()

    def backup(self, rel: str, stamp: str, port: int) -> tuple[str, str]:
        name = f"{BACKUP_DIR}/ab_local.cfg.{port}.bak-{stamp}"
        out, rc = self.run(f"mkdir -p -m 700 {shlex.quote(self.path(BACKUP_DIR))} && "
                           f"cp -a {shlex.quote(self.path(rel))} {shlex.quote(self.path(name))} && "
                           f"md5sum < {shlex.quote(self.path(name))}")
        if rc != 0:
            raise CouldNotLook(f"backup failed: {out.strip()[:160]}")
        return name, out.split()[0] if out.split() else ""

    def replace(self, rel: str, data: bytes) -> None:
        target, tmp = self.path(rel), self.path(rel) + TMP_SUFFIX
        mode = self.sftp.stat(target).st_mode & 0o7777
        with self.sftp.open(tmp, "wb") as fh:
            fh.write(data)
        self.sftp.chmod(tmp, mode)
        self.sftp.posix_rename(tmp, target)

    def restore(self, rel: str, backup_rel: str) -> bool:
        _out, rc = self.run(f"cat {shlex.quote(self.path(backup_rel))} > {shlex.quote(self.path(rel))}")
        return rc == 0

    def close(self):
        self.sftp.close()
        self.client.close()


# ------------------------------------------------------------------ the run

def _ledger():
    """ktp-wave-ledger.py, for its ET clock: Windows Python may have no tz database."""
    name = "ktp_wave_ledger"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "ktp-wave-ledger.py"))
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


def in_window(now: float) -> bool:
    t = _ledger().et_local(now)
    return WINDOW_ET[0] <= (t.hour, t.minute) < WINDOW_ET[1]


@dataclass
class Deps:
    game: object                                   # GameHostIO-shaped
    mysql_exec: ktp_mysql_ro.Exec
    rcon: Callable[[str, int, str, str], str] = rcon_read
    now: Callable[[], float] = time.time


@dataclass
class Outcome:
    code: int
    action: str
    facts: dict = field(default_factory=dict)


def ledger_line(host: str, port: int, ip: str, arm: str, out: Outcome) -> str:
    from datetime import datetime
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    keys = ("before_md5", "after_md5", "backup", "backup_md5", "live_sys_ticrate",
            "live_sv_unlag_estimator", "open_matches", "stale_open_matches", "reason")
    rest = " ".join(f"{k}={out.facts[k]!r}" if " " in str(out.facts[k]) else f"{k}={out.facts[k]}"
                    for k in keys if k in out.facts)
    return (f"LEDGER tick-ab {stamp} {host}:{port} ({ip}:{port}) arm={arm} action={out.action} "
            f"file=~/dod-{port}/{CFG_REL} {rest} effective=next-map-change").rstrip()


def execute(host: str, port: int, arm: str, apply: bool, base_md5: str, deps: Deps,
            facts: Optional[dict] = None) -> Outcome:
    """`facts` fills as the run goes, so a refusal's ledger line still says what was seen."""
    facts = {} if facts is None else facts
    h = topology_host(host)
    if port not in h.ports:
        raise CouldNotLook(f"{host} runs no instance on {port}")
    endpoint = f"{h.ip}:{port}"

    if in_window(deps.now()):
        raise Refused("inside 02:45-03:15 ET around the nightly restart; write before 02:45")

    cfg_rel = f"dod-{port}/{CFG_REL}"
    try:
        current = deps.game.read(cfg_rel)
        dodserver = deps.game.read(f"dod-{port}/{DODSERVER_REL}").decode("utf-8", "replace")
    except OSError as exc:
        raise CouldNotLook(f"could not read the instance's config files ({exc})")
    facts["before_md5"] = md5(current)

    check_dodserver_order(dodserver)
    plan = plan_edit(current, arm, base_md5)
    facts["after_md5"] = md5(plan.after)

    password = rcon_password_from(dodserver)
    live = {c: deps.rcon(h.ip, port, password, c) for c in READ_ONLY_CVARS}
    facts["live_sys_ticrate"] = live["sys_ticrate"]
    facts["live_sv_unlag_estimator"] = live["sv_unlag_estimator"]
    if live["sv_unlag_estimator"] != "0":
        raise Refused(f"live sv_unlag_estimator is {live['sv_unlag_estimator']!r}, not 0; the "
                      "tick A/B never runs beside an armed estimator")
    try:
        live_tick = float(live["sys_ticrate"])
    except ValueError:
        raise CouldNotLook(f"live sys_ticrate {live['sys_ticrate']!r} is not a number")
    if live_tick not in (1500.0, float(TREATED)):
        raise Refused(f"live sys_ticrate is {live['sys_ticrate']}, neither arm; find out why first")

    rows, stale = open_match_rows(deps.mysql_exec, endpoint, deps.now())
    facts["open_matches"] = len(rows)
    facts["stale_open_matches"] = len(stale)
    if rows:
        raise Refused(f"{len(rows)} open match row(s) on {endpoint} in ktp_ac_match_index: "
                      + "; ".join(r.replace("\t", " ") for r in rows[:3]))

    if plan.noop:
        return Outcome(OK, "already-in-arm", facts)
    if not apply:
        return Outcome(OK, "dry-run-would-write", facts)

    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(deps.now()))
    backup, backup_md5 = deps.game.backup(cfg_rel, stamp, port)
    facts["backup"], facts["backup_md5"] = "~/" + backup, backup_md5
    if backup_md5 != md5(current):
        raise CouldNotLook(f"backup md5 {backup_md5} is not the file's {md5(current)}; nothing written")
    deps.game.replace(cfg_rel, plan.after)
    landed = deps.game.read(cfg_rel)
    if landed != plan.after:
        restored = deps.game.restore(cfg_rel, backup)
        raise CouldNotLook(f"file on the host is {md5(landed)}, not the planned {md5(plan.after)}; "
                           + ("backup restored" if restored else "RESTORE FAILED, restore ~/" + backup + " by hand"))
    return Outcome(OK, "written", facts)


def _connect_game(host: str):
    return GameHostIO(ktp_hosts_connect.connect(host))


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 epilog="See the module docstring for every refusal.")
    ap.add_argument("--host", required=True, choices=[h.key for h in GAME_HOSTS])
    ap.add_argument("--port", required=True, type=int)
    ap.add_argument("--arm", required=True, choices=ARMS,
                    help="667 inserts the arm line; 1500 removes it (back to the control bytes)")
    ap.add_argument("--apply", action="store_true", help="write; without it this is a dry run")
    ap.add_argument("--base-md5", default=CONTROL_MD5,
                    help="md5 of the control ab_local.cfg (default: the 2026-12-10 fleet value)")
    args = ap.parse_args(argv)

    require_current(__file__, also=["ktp_fleet_topology.py", "ktp_mysql_ro.py", "ktp_exit_codes.py",
                                    "ktp_hosts_connect.py", "ktp_hostkeys.py", "ktp-wave-ledger.py"],
                    purpose="change one instance's sys_ticrate arm")

    ip = topology_host(args.host).ip
    game = None
    facts: dict = {}
    try:
        game = _connect_game(args.host)
        deps = Deps(game=game, mysql_exec=ktp_mysql_ro._ssh_exec_factory(),
                    rcon=rcon_read, now=time.time)
        out = execute(args.host, args.port, args.arm, args.apply, args.base_md5, deps, facts)
    except Refused as exc:
        out = Outcome(FINDING, "refused", {**facts, "reason": str(exc)[:240]})
        print(f"REFUSED: {exc} (nothing written)", file=sys.stderr)
    except CouldNotLook as exc:
        out = Outcome(COULD_NOT_LOOK, "could-not-look", {**facts, "reason": str(exc)[:240]})
        print(f"COULD NOT LOOK: {exc}", file=sys.stderr)
    except Exception as exc:  # an unexpected crash is never a pass
        out = Outcome(COULD_NOT_LOOK, "crashed", {**facts, "reason": type(exc).__name__})
        print(f"COULD NOT LOOK: {type(exc).__name__}: {exc}", file=sys.stderr)
    finally:
        if game is not None:
            game.close()
    print(ledger_line(args.host, args.port, ip, args.arm, out))
    return out.code


if __name__ == "__main__":
    sys.exit(main())
