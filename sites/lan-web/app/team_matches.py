"""One team's weekend, next match first: group rounds on whichever day staff put
them, then playoff series once the bracket is drawn, then results.

Holds the same publish gates as /schedule and /bracket, so a team page never
shows a pairing staff have not released. Every read fails soft: this is a view
of the schedule, never the reason the team page fails."""
from __future__ import annotations

import datetime as _dtm

from . import bracket as bkt
from . import common, seeding
from . import schedule as sched


def _safe(read, fallback):
    try:
        return read()
    except Exception:
        return fallback


def _start(time) -> int | None:
    return sched.parse_clock(str(time or "").split(" – ")[0]) if time else None


def zone_at(day, minutes) -> str:
    """The venue's zone abbreviation on that day (EDT in June, EST in winter)."""
    try:
        when = _dtm.datetime.combine(day or _dtm.date.today(), _dtm.time(), common.event_tz())
        when += _dtm.timedelta(minutes=minutes or 0)
        return when.tzname() or ""
    except Exception:
        return ""


def _row(stage: str, label: str, day, time, m: dict, link: str, order: int) -> dict:
    start = _start(time)
    return {
        "stage": stage, "label": label, "day": day,
        "day_name": day.strftime("%A") if day else None,
        "time": time or None, "zone": zone_at(day, start) if time else "",
        "opponent": m.get("opponent"), "opp_tag": m.get("opp_tag"),
        "pending": None if m.get("opponent") else m.get("pending"),
        "station": m.get("station"), "map": m.get("map"),
        "best_of": m.get("best_of") or 1, "status": m.get("status"),
        "result": m.get("result"), "our_score": m.get("our_score"),
        "opp_score": m.get("opp_score"), "forfeit": m.get("forfeit"),
        "link": link, "_key": (day.toordinal() if day else 0, 0 if stage == "Group stage" else 1,
                               start if start is not None else 24 * 60, order),
    }


def _playoff_day(days, m: dict):
    """The date a series starts on: the playoff day, or the day before for one the
    edition plays that evening."""
    if not days:
        return None
    return sched.played_on(days.playoffs + _dtm.timedelta(days=m.get("day_offset") or 0),
                           m.get("time"))


def for_team(team_id: int, staff: bool = False) -> dict:
    """{'next', 'upcoming', 'results', 'sat_hidden', 'sun_hidden'} for one team.

    'next' is the first match not yet final (a live one counts), 'upcoming' the
    rest still to play in order, 'results' the finished ones in the order played."""
    from . import ics
    group = _safe(lambda: sched.team_schedule(team_id), [])
    series = _safe(lambda: bkt.team_bracket(team_id), [])
    sat_hidden = bool(group) and not seeding.reveal_schedule(
        staff, seeding.is_published("schedule_sat_published"))
    sun_hidden = bool(series) and not seeding.reveal_schedule(
        staff, seeding.is_published("schedule_sun_published"))
    days = _safe(ics.days, None)
    rows = []
    if not sat_hidden:
        rows += [_row("Group stage", f"Round {m['round']}", m.get("day"), m.get("time"), m,
                      f"schedule#match-{m['id']}" if m.get("id") else "schedule", m["round"])
                 for m in group]
    if not sun_hidden:
        rows += [_row("Playoffs", m["label"], _playoff_day(days, m), m.get("time"), m,
                      f"bracket#bkt-{m['mkey']}" if m.get("mkey") else "bracket", i)
                 for i, m in enumerate(series)]
    rows.sort(key=lambda r: r["_key"])
    todo = [r for r in rows if r["status"] != "final"]
    return {
        "next": todo[0] if todo else None,
        "upcoming": todo[1:],
        "results": [r for r in rows if r["status"] == "final"],
        "group": [r for r in rows if r["stage"] == "Group stage"],
        "playoffs": [r for r in rows if r["stage"] == "Playoffs"],
        "sat_hidden": sat_hidden, "sun_hidden": sun_hidden,
        "multi_day": len({r["day"] for r in rows if r["day"]}) > 1,
    }
