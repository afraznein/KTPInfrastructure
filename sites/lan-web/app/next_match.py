"""A rostered player's next match: the first unplayed group match, else the first
unplayed playoff series, with only what the public pages already show.

Follows the same publish gates as /schedule and /bracket, so the block never
tells a player a pairing that staff have not released."""
from __future__ import annotations

import datetime

from . import bracket, common, seeding
from . import schedule as sched


def _zone() -> str:
    try:
        return datetime.datetime.now(common.event_tz()).tzname() or ""
    except Exception:
        return ""


def _with_zone(clock, day=None) -> str:
    if not clock:
        return ""
    if day is not None:
        from .team_matches import zone_at
        zone = zone_at(day, sched.parse_clock(str(clock).split(" – ")[0]))
    else:
        zone = _zone()
    return f"{clock} {zone}".strip()


def _day_name(day) -> str | None:
    return day.strftime("%A") if day else None


def _group(team_id: int, staff: bool, captain: bool) -> dict | None:
    if not seeding.reveal_schedule(staff, seeding.is_published("schedule_sat_published")):
        return None
    mine = [m for m in sched.get_matches()
            if team_id in (m["team_a_id"], m["team_b_id"]) and m["status"] != "final"]
    if not mine:
        return None
    m = min(mine, key=lambda r: (r["round"], r["id"]))
    us_a = m["team_a_id"] == team_id
    plan = sched.slot_plan()
    clock = sched.match_time(plan, sched.slot_times(plan=plan), sched.round_times(plan=plan),
                             m["round"], m.get("a_seed"), m.get("b_seed"))
    report = captain and not sched.results_locked()
    day = sched.played_on(sched.round_day(m["round"]), clock)
    return {"stage": "Group stage", "label": f"Round {m['round']}",
            "opponent": m["b_name"] if us_a else m["a_name"], "pending": None,
            "day": _day_name(day),
            "time": _with_zone(clock, day), "server": m["station"], "map": m["map"],
            "page": "schedule", "anchor": f"match-{m['id']}",
            "report": report, "veto": None}


def _playoff(team_id: int, staff: bool, captain: bool) -> dict | None:
    if not seeding.reveal_schedule(staff, seeding.is_published("schedule_sun_published")):
        return None
    from . import ics
    meta = bracket.active_by_key()
    try:
        days = ics.days()
    except Exception:
        days = None
    for r in bracket.get_bracket():
        if team_id not in (r["team_a_id"], r["team_b_id"]) or r["status"] == "final":
            continue
        us_a = r["team_a_id"] == team_id
        opponent = r["b_name"] if us_a else r["a_name"]
        both = bool(r["team_a_id"] and r["team_b_id"])
        day = bracket.match_day(r["mkey"], days)
        return {"stage": "Playoffs", "label": meta.get(r["mkey"], {}).get("label", r["mkey"]),
                "opponent": opponent if both else None,
                "pending": None if both else bracket.source_label(
                    r.get("source_b") if us_a else r.get("source_a"), meta),
                "day": _day_name(day),
                "time": _with_zone(bracket.match_time(r["mkey"]), day), "server": r["station"],
                "map": r.get("map"), "page": "bracket", "anchor": f"bkt-{r['mkey']}",
                "report": captain and both, "veto": r["mkey"] if both else None}
    return None


def for_ident(ident: dict | None, staff: bool = False, drawn: bool = True) -> dict | None:
    """The block for this roster row, or None: no row, nothing drawn, or nothing left to play."""
    if not ident or not ident.get("team_id") or not drawn:
        return None
    captain = bool(ident.get("is_captain"))
    try:
        return (_group(ident["team_id"], staff, captain)
                or _playoff(ident["team_id"], staff, captain))
    except Exception:
        return None  # a hint, never the reason a page fails
