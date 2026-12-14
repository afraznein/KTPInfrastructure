"""Drive and judge KTPGrenadeLoadout's spawn window with real bot grenades.

Loadout writes an absolute grenade count a short delay after each spawn and has to
subtract a grenade thrown inside that delay. Loadout 1.0.13 counted
`dod_grenade_entity_tracked`, which fires at DETONATION, so a grenade from the
previous life that went off just after respawn cost the player a grenade. A test on
the dodx dispatch natives would have passed 1.0.13, because it encodes the same
belief about when the forward fires. KTPGrenadeDrive therefore catches grenades the
bots' own AI throws (no server-side weapon switch reaches a new_bot bot, so a throw
cannot be forced) and lets the game's own Detonate path explode them; it only chooses
WHEN.

Two legs, each judged from the `[GD]` lines and Loadout's own debug line
(`[KTPGrenadeLoadout] Player <id>: ... set=<n>`, on while the drive runs):

  a  a bot throws, the drive kills it, holds the grenade until it respawns, then detonates it while
     he is still queued. Respawned count must equal the configured count.
     1.0.13 sets configured - 1.
  b  (test-mode Loadout, window widened to 10 s) a bot throws inside its window, the
     grenade is held until the task has run. Count must be configured - throws.
     1.0.12 and 1.0.13 both refund it.

  c  a measurement, not a regression check: how soon after dod_client_spawn does a
     count written with dodx_set_grenade_ammo stick? Loadout is switched off for the
     leg; one bot is killed once per offset (the spawn frame, the next frame, 0.1 s
     and Loadout's shipped 0.5 s as the control), the drive writes a count different
     from the class default and reads it back a second later. The shortest offset
     that sticks is what Loadout's delay could shrink to.

Verdicts: `ok`; `regression` (the leg ran as designed and the count is wrong);
`not_exercised` (no throw, no respawn, the detonation or throw landed outside the
window, a production Loadout for leg b). `not_exercised` is never a pass.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

CODE = "grenade_loadout_spawn_window"
CONFIGURED = 2
INI = (
    "; Lane B grenade_loadout_scenario: every class gets the same count, so the\n"
    "; expected value does not depend on which bot the drive picks.\n"
    + "".join(f"{c} = {CONFIGURED}\n" for c in (
        "garand", "carbine", "thompson", "grease", "sniper", "bar", "30cal",
        "bazooka", "kar", "k43", "mp40", "mp44", "scharfschutze", "fg42",
        "scopedfg42", "mg34", "mg42", "panzerjager", "enfield", "sten",
        "marksman", "bren", "piat"))
)
WINDOW_A = 0.5
LEG_TIMEOUT = 420.0

_KV = re.compile(r"(\w+)=(-?[0-9.]+)")
_LOADOUT = re.compile(r"\[KTPGrenadeLoadout\] Player (\d+): (.*)")
C_OFFSETS = (0.0, -1.0, 0.1, 0.5)
C_CONTROL = 0.5
C_OFFSET_TOL = 0.02
_C_LABEL = {0.0: "spawn frame", -1.0: "next frame", 0.1: "0.1 s", 0.5: "0.5 s"}


def _leg(name: str, status: str, detail: str, **extra) -> dict:
    return {"leg": name, "status": status, "detail": detail, **extra}


def judge_leg(body: str, leg: str) -> dict:
    """Pure: verdict for one leg from the log lines written after it started."""
    lines = body.splitlines()
    for line in lines:
        if "[GD] ABORT" in line:
            return _leg(leg, "not_exercised",
                        "the drive aborted: " + line.split("[GD] ABORT", 1)[1].strip())

    def first(marker: str, start: int = 0) -> int:
        for i in range(start, len(lines)):
            if marker in lines[i]:
                return i
        return -1

    if leg == "c":
        return judge_leg_c(lines)

    begin = first("[GD] BEGIN")
    end = first("[GD] END", max(begin, 0))
    if begin < 0 or end < 0:
        return _leg(leg, "pipeline", "the grenade drive did not log BEGIN..END")
    spawn = first("[GD] SPAWN", begin)
    thrown = first("[GD] THROWN", begin)
    result = first("[GD] RESULT", begin)
    if spawn < 0 or thrown < 0 or result < 0:
        return _leg(leg, "pipeline", "the drive ended without SPAWN, THROWN and RESULT")
    bot = dict(_KV.findall(lines[thrown])).get("id")

    processed = -1
    loadout = {}
    for i in range(spawn, len(lines)):
        m = _LOADOUT.search(lines[i])
        if m and m.group(1) == bot:
            processed, loadout = i, dict(_KV.findall(m.group(2)))
            break
    if processed < 0:
        return _leg(leg, "not_exercised",
                    f"Loadout logged no processing line for player {bot} after the "
                    "respawn (ini not loaded, ktp_grenade_loadout_debug not on, or the "
                    "class is left at the game default)")

    res = dict(_KV.findall(lines[result]))
    ammo, expected = int(res["ammo"]), int(res["expected"])
    facts = {"bot": int(bot), "ammo": ammo, "expected": expected,
             "loadout": {k: int(v) for k, v in loadout.items() if v.lstrip("-").isdigit()}}

    if leg == "a":
        tracked = first("[GD] TRACKED", spawn)
        if tracked < 0:
            return _leg(leg, "not_exercised",
                        "the held grenade never reached dodx's Detonate trace after the "
                        "respawn", **facts)
        since = float(dict(_KV.findall(lines[tracked])).get("since_spawn", "-1"))
        facts["detonated_after_spawn_s"] = since
        if tracked > processed or not (0.0 <= since < WINDOW_A):
            return _leg(leg, "not_exercised",
                        f"the detonation landed {since:.3f} s after the respawn, after "
                        "Loadout had processed the player, so the window was not "
                        "exercised", **facts)
        if ammo != expected:
            return _leg(leg, "regression",
                        f"a previous-life grenade that detonated {since:.3f} s after the "
                        f"respawn left player {bot} with {ammo} grenades, configured "
                        f"{expected} (Loadout counted thrown="
                        f"{facts['loadout'].get('thrown')}): detonations are being "
                        "counted as throws", **facts)
        return _leg(leg, "ok",
                    f"previous-life grenade detonated {since:.3f} s after the respawn, "
                    f"inside the window; player {bot} kept {ammo}", **facts)

    if thrown > processed:
        return _leg(leg, "not_exercised",
                    "the throw landed after Loadout had already processed the player "
                    "(an earlier spawn in the same wave armed the batch task)", **facts)
    if ammo != expected:
        return _leg(leg, "regression",
                    f"a real throw inside the spawn window left player {bot} with "
                    f"{ammo} grenades, expected {expected} (Loadout counted thrown="
                    f"{facts['loadout'].get('thrown')}): the throw was refunded",
                    **facts)
    return _leg(leg, "ok",
                f"a real throw inside the window was subtracted; player {bot} has "
                f"{ammo}", **facts)


def judge_leg_c(lines: list[str]) -> dict:
    """Pure: the write-delay measurement from the drive's WRITE and SAMPLE lines."""
    if not any("[GD] BEGIN leg=c" in l for l in lines) or not any("[GD] END leg=c" in l for l in lines):
        return _leg("c", "pipeline", "the grenade drive did not log BEGIN..END for leg c")
    writes = [dict(_KV.findall(l.split("[GD] WRITE", 1)[1])) for l in lines if "[GD] WRITE leg=c" in l]
    samples = []
    for line in lines:
        if "[GD] SAMPLE leg=c" not in line:
            continue
        kv = dict(_KV.findall(line.split("[GD] SAMPLE", 1)[1]))
        samples.append({"sample": int(kv["sample"]), "offset": float(kv["offset"]),
                        "since_spawn": float(kv["since_spawn"]),
                        "before": int(kv["before"]), "target": int(kv["target"]),
                        "ammo": int(kv["ammo"]), "stuck": kv["stuck"] == "1"})
    for w in writes:
        if w.get("ok") != "1":
            return _leg("c", "not_exercised", f"dodx_set_grenade_ammo refused a write: {w}",
                        samples=samples)
    # Matched by index: Pawn's %.2f prints the 0.5 s control as 0.49.
    if [s["sample"] for s in samples] != list(range(len(C_OFFSETS))):
        return _leg("c", "not_exercised",
                    f"{len(samples)} of {len(C_OFFSETS)} samples were taken", samples=samples)
    for s, want in zip(samples, C_OFFSETS):
        if abs(s["offset"] - want) > C_OFFSET_TOL:
            return _leg("c", "not_exercised",
                        f"sample {s['sample']} logged offset {s['offset']}, expected {want}",
                        samples=samples)
        s["offset"] = want
    for s in samples:
        if s["before"] == s["target"]:
            return _leg("c", "not_exercised",
                        f"a sample wrote the class default, so it cannot tell: {s}", samples=samples)
    shortest = next((s["offset"] for s in samples if s["stuck"]), None)
    facts = {"samples": samples,
             "shortest_sticking": _C_LABEL[shortest] if shortest is not None else None}
    table = ", ".join(f"{_C_LABEL[s['offset']]} {'sticks' if s['stuck'] else 'lost'}"
                      for s in samples)
    control = next(s for s in samples if s["offset"] == C_CONTROL)
    if not control["stuck"]:
        return _leg("c", "regression",
                    f"a count written {_C_LABEL[C_CONTROL]} after spawn, Loadout's shipped "
                    f"delay, did not stick ({table})", **facts)
    return _leg("c", "ok", f"{table}; shortest that sticks: {facts['shortest_sticking']}",
                **facts)


def judge(legs: list[dict]) -> dict:
    statuses = [leg["status"] for leg in legs]
    status = ("regression" if "regression" in statuses
              else "pipeline" if "pipeline" in statuses
              else "not_exercised" if "not_exercised" in statuses else "ok")
    detail = "; ".join(f"{leg['leg']}: {leg['status']} ({leg['detail']})" for leg in legs)
    return {"code": CODE, "status": status, "detail": detail, "legs": legs}


def _run_leg(handle, log_path: Path, leg: str) -> dict:
    before = len(log_path.read_text(errors="replace").splitlines())
    handle.rcon(f"ktp_gd_run {leg} {CONFIGURED}")
    deadline = time.monotonic() + LEG_TIMEOUT
    while time.monotonic() < deadline:
        body = "\n".join(log_path.read_text(errors="replace").splitlines()[before:])
        if "[GD] END" in body or ("[GD] ABORT" in body and "[GD] BEGIN" not in body):
            return judge_leg(body, leg)
        time.sleep(1.0)
    return _leg(leg, "pipeline", f"no [GD] END within {LEG_TIMEOUT:.0f} s")


def run(handle, log_path: Path) -> dict:
    legs = []
    for leg in ("a", "b", "c"):
        try:
            legs.append(_run_leg(handle, log_path, leg))
        except Exception as exc:  # noqa: BLE001
            # A server that stops answering mid-leg is the drive's fault until shown otherwise;
            # report it and keep the rest of the run's evidence.
            legs.append(_leg(leg, "pipeline", f"server stopped answering: {exc}"))
            break
    return judge(legs)
