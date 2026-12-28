"""The weekend line, compact: the edition's run of stages at the head of
Schedule and Playoffs, and which group rounds are on now and next. Each read
fails soft, because a status line must never be why the page fails."""
from __future__ import annotations

import datetime as _dtm


def _safe(read, fallback):
    try:
        return read()
    except Exception:
        return fallback


def _today(now=None):
    """The event day at the venue: a night that runs past midnight is still its own day."""
    from . import common
    from . import schedule as sched
    now = now or _dtm.datetime.now(_dtm.timezone.utc)
    wall = now.astimezone(common.event_tz()).replace(tzinfo=None)
    return (wall - _dtm.timedelta(minutes=sched.NIGHT_ENDS)).date()


def round_dates(matches: list[dict], d=None) -> dict:
    """Round number -> the event day it plays on; {} until the edition has dates."""
    from . import ics
    from . import schedule as sched
    d = d or _safe(ics.days, None)
    if not d:
        return {}
    chosen = _safe(lambda: sched.round_days(d), {})
    return {m["round"]: chosen.get(m["round"], d.group) for m in matches}


def group_day():
    """The first day of group play, or None until the edition's dates are set.
    A round staff put on an earlier day (a Friday) makes that day the first."""
    from . import ics
    return group_day_first(_safe(ics.days, None))


def group_day_first(d):
    from . import schedule as sched
    if not d:
        return None
    return min([d.group, *_safe(lambda: sched.round_days(d), {}).values()])


def _group_day_names(d) -> str:
    from . import schedule as sched
    days = sorted({d.group, *_safe(lambda: sched.round_days(d), {}).values()})
    return " and ".join(x.strftime("%A") for x in days)


def _playoff_day_names(d) -> str:
    """The playoff day, led by the evening before when the first round is played then."""
    from . import bracket as bkt
    if not _safe(bkt.eve_rows, []):
        return d.playoffs.strftime("%A")
    eve = d.playoffs - _dtm.timedelta(days=1)
    return f"{eve:%A} evening and {d.playoffs:%A}"


def first_match(today=None) -> dict | None:
    """When group play starts, for people booking travel: {"day", "time"}. Read
    from the same timetable as the calendar. None until the dates are set, and
    once that day is past."""
    from . import ics
    from . import schedule as sched
    d = _safe(ics.days, None)
    label = _safe(sched.round_times, {}).get(1) if d else None
    if not label:
        return None
    chosen = _safe(lambda: sched.round_days(d), {})
    day = sched.played_on(chosen.get(1, d.group), label)
    if day < (today or _today()):
        return None
    return {"day": day.strftime("%A"), "time": label.split(" – ")[0]}


def first_match_line() -> str:
    """first_match() as the one sentence every page uses, or ""."""
    m = _safe(first_match, None)
    return f"Round 1 starts {m['day']} at {m['time']}. Times can still move." if m else ""


def round_states(matches: list[dict], group_day=None, today=None, dates=None) -> dict[int, str]:
    """Round number -> "done" | "now" | "next" | "".

    A round is done once every match in it is final. Once any result or live
    match exists, the first unfinished round is on now and the one after it is
    next, unless `dates` puts that round on a later day: overnight it is only
    next. Before that, round 1 is next only on the group day itself, so a
    schedule published weeks early does not say "next" for a month."""
    rounds: dict[int, list[dict]] = {}
    for m in matches:
        rounds.setdefault(m["round"], []).append(m)
    out = {r: ("done" if all(m["status"] == "final" for m in ms) else "")
           for r, ms in sorted(rounds.items())}
    open_rounds = [r for r, s in out.items() if not s]
    if not open_rounds:
        return out
    started = any(m["status"] in ("final", "live") for m in matches)
    first = open_rounds[0]
    day = (dates or {}).get(first)
    under_way = any(m["status"] in ("final", "live") for m in rounds[first])
    if started and not under_way and day is not None and day > (today or _today()):
        out[first] = "next"
    elif started:
        out[open_rounds[0]] = "now"
        if len(open_rounds) > 1:
            out[open_rounds[1]] = "next"
    elif group_day is not None and group_day == (today or _today()):
        out[open_rounds[0]] = "next"
    return out


def _final(is_admin: bool):
    """The title match's winner, once the bracket is public (staff see it before)."""
    from . import db, seeding
    from .config import edition
    if not seeding.reveal_schedule(is_admin, seeding.is_published("schedule_sun_published")):
        return False, None
    row = db.query_one(
        "SELECT b.winner_team_id, t.name FROM lan_bracket b LEFT JOIN lan_teams t "
        "ON t.id = b.winner_team_id WHERE b.edition=%s AND b.mkey='F'", (edition(),))
    if row is None:
        return False, None
    return True, (row["name"] if row["winner_team_id"] else None)


def stages(is_admin: bool, matches: list[dict] | None = None) -> list[dict]:
    """Registration, Field set, Group stage, Playoffs, Champion: done, then at
    most one now, then next. Each carries the route that owns it, or None."""
    from . import event_field, ics, seeding, registration
    from . import schedule as sched
    days = _safe(ics.days, None)
    reg_open = _safe(registration.is_open, False)
    drawn = _safe(event_field.schedule_drawn, False)
    if matches is None:
        matches = _safe(sched.get_matches, [])
    public_sat = _safe(lambda: seeding.reveal_schedule(
        is_admin, seeding.is_published("schedule_sat_published")), False)
    if not public_sat:
        matches = []
    bracket_up, champion = _safe(lambda: _final(is_admin), (False, None))
    group_day = _group_day_names(days) if days else "Saturday"
    playoff_day = _playoff_day_names(days) if days else "Sunday"

    group_done = bool(matches) and all(m["status"] == "final" for m in matches)
    states = round_states(matches, group_day_first(days), dates=round_dates(matches, days)) if matches else {}
    now_round = next((r for r, s in states.items() if s == "now"), None)
    # Between two days of group play no round is on, but the stage is.
    resumes = None if now_round is not None or "done" not in states.values() else next(
        (r for r, s in states.items() if s == "next"), None)

    if champion:
        st = ["done", "done", "done", "done", "done"]
    elif bracket_up and group_done:
        st = ["done", "done", "done", "now", "next"]
    elif now_round is not None or resumes is not None:
        st = ["done", "done", "now", "next", "next"]
    elif group_done:
        st = ["done", "done", "done", "next", "next"]
    elif drawn:
        st = ["done", "done", "next", "next", "next"]
    elif reg_open:
        st = ["now", "next", "next", "next", "next"]
    else:
        st = ["done", "now", "next", "next", "next"]

    if now_round is not None:
        group_note = f"round {now_round} of {len(states)} now"
    elif resumes is not None:
        group_note = f"round {resumes} of {len(states)} next"
    elif group_done:
        group_note = f"{len(states)} rounds played"
    else:
        group_note = group_day
    return [
        {"label": "Registration", "route": "registration", "state": st[0],
         "note": "open now" if st[0] == "now" else "closed"},
        {"label": "Field set", "route": "teams", "state": st[1],
         "note": "seeded" if drawn else "date to come"},
        {"label": "Group stage", "route": "schedule", "state": st[2], "note": group_note},
        {"label": "Playoffs", "route": "bracket", "state": st[3], "note": playoff_day},
        {"label": "Champion", "route": "placements" if champion else None, "state": st[4],
         "note": champion or ""},
    ]
