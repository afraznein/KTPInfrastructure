"""Drive and judge the own-weapon kill scenario (stats_logging 1.41.0, KTPHLStatsX migration 051).

stats_logging stamps the first owner on every primary it sees in a player's hands and follows the
weapon entity through the weaponbox to whoever picks it up. A kill with a gun whose first owner is
the victim logs `"<killer>" triggered "own_weapon_kill" against "<victim>" with "<weapon>"`.

KTPAssistDrive's `ktp_ow_run` kills teammate A for real, has teammate B press the drop key and puts B
on the gun A dropped, logs every `dod_client_weaponpickup` the game fires for B as `[OW] FWD`, and then
dispatches a teamkill of A by B with A's gun.

Before that it plants the case that once broke the ledger: a third player C with the same kind of gun
dies on the spot where B will take A's, and A dies well away from it. C's gun is then the older one
and the nearer one, so a ledger that goes by position credits C's gun and logs nothing for A. `[OW]
OLDER` says it was planted and `from_older` / `from_death` on the pickup say which was nearer. Without
a third player holding that gun the plant is skipped, and the verdict says so.

The fixture also guards the ways the bots used to spoil it. A's gun must not have reached it as a
pickup: after a round restart the primary can be reported as one, and the ledger then holds the gun
as nobody's. A and B are in god mode until their part is done. And if B's drop lands it on another gun
that it takes at once, B drops that one too.

Verdicts:
  ok              the game's own pickup reached the forward and B logged exactly one own_weapon_kill,
                  naming A and A's gun
  pipeline        B logged none, more than one, or one naming the wrong victim or gun
  not_exercised   no suitable teammates, or the game never handed B the gun
"""

from __future__ import annotations

import re
import time

CODE = "own_weapon_kill_scenario"
_BEGIN = re.compile(r"\[OW\] BEGIN a=\d+ aname=(\S+) b=\d+ bname=(\S+) wpn=(\S+)")
_END = re.compile(r"\[OW\] END mode=(real|synthetic)")
_ABORT = "[OW] ABORT"
_OLDER = re.compile(r"\[OW\] OLDER c=\d+ cname=(\S+)")
_OLDER_OFF = re.compile(r"\[OW\] OLDER off (.+)")
_PICKUP = re.compile(r"\[OW\] FWD id=\d+ wpn=\d+ value=1 from_death=(\d+) from_older=(\d+)")
_LINE = re.compile(r'"([^"<]*)<\d+><[^>]*><[^>]*>" triggered "own_weapon_kill" against '
                   r'"([^"<]*)<\d+><[^>]*><[^>]*>" with "([^"]+)"')


def _older_gun(body: str, aname: str, wpn: str) -> tuple[bool, str]:
    """Whether another player's older gun was the nearer one at the pickup, and how to say it."""
    older, off, pickups = _OLDER.search(body), _OLDER_OFF.search(body), _PICKUP.findall(body)
    if off or not older or not pickups:
        return False, f"no older gun was planted ({off.group(1).strip() if off else 'not in the trace'})"
    from_a, from_c = (int(n) for n in pickups[-1])
    where = f"{older.group(1)}'s older {wpn} was dropped {from_c} units from the pickup, {aname}'s {from_a}"
    return from_c < from_a, where


def judge(body: str) -> dict:
    """Pure: verdict from the log window between ktp_ow_run and [OW] END."""
    if _ABORT in body:
        return {"code": CODE, "status": "not_exercised", "detail": body.split(_ABORT, 1)[1].splitlines()[0].strip()}
    begin, end = _BEGIN.search(body), _END.search(body)
    if not begin or not end:
        return {"code": CODE, "status": "pipeline", "detail": "own-weapon drive did not produce a complete BEGIN..END window"}
    aname, bname, wpn = begin.groups()
    # The other bots keep fighting, and one of them can really be killed with its own gun.
    lines = [line for line in _LINE.findall(body) if line[0] == bname]
    if end.group(1) == "synthetic" and lines in ([], [(bname, aname, wpn)]):
        return {"code": CODE, "status": "not_exercised",
                "detail": f"the game handed {bname} no gun in 8 s, so there was no real pickup to follow"}
    nearer, where = _older_gun(body, aname, wpn)
    if len(lines) != 1:
        detail = f"expected one own_weapon_kill line from {bname}, saw {len(lines)}"
        if not lines and nearer:
            detail += f"; {where}: the ledger went by position, not by the gun {bname} picked up"
        return {"code": CODE, "status": "pipeline", "detail": detail}
    if lines[0] != (bname, aname, wpn):
        return {"code": CODE, "status": "pipeline",
                "detail": f"own_weapon_kill names {lines[0][0]} -> {lines[0][1]} with {lines[0][2]}, "
                          f"expected {bname} -> {aname} with {wpn}"}
    return {"code": CODE, "status": "ok",
            "detail": f"game pickup reached dod_client_weaponpickup; {bname} -> {aname} with {wpn} logged once; "
                      + (f"proved against an older gun: {where}" if nearer else f"older gun not tested: {where}")}


def run(handle, log_path, timeout: float = 30.0) -> dict:
    before = len(log_path.read_text(errors="replace").splitlines())
    handle.rcon("ktp_ow_run")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = "\n".join(log_path.read_text(errors="replace").splitlines()[before:])
        if _END.search(body) or _ABORT in body:
            time.sleep(6.0)  # the capture ring flushes every 5 s
            return judge("\n".join(log_path.read_text(errors="replace").splitlines()[before:]))
        time.sleep(1.0)
    return {"code": CODE, "status": "pipeline", "detail": f"no [OW] END within {timeout:.0f} s"}
