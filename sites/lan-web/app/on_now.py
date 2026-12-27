"""Which match is being played on each server, worked out from what the weekend
already records: the timetable, the server staff gave the match (which is also
the "you're up" call to both captains), and the results.

Nobody marks a match as started, so a start is inferred and errs on the quiet
side: see playing(). Reads fail soft; /watch must not fail over this."""
from __future__ import annotations

import datetime as _dtm

from . import bracket as bkt
from . import common, db
from . import schedule as sched
from .config import edition

# How far past its slot an unreported match may still be running: overtime, a slow
# changeover. After that the likelier story is a result nobody entered.
OVERRUN_MINUTES = 45

GROUP, PLAYOFF = "schedule", "bracket"


def _safe(read, fallback):
    try:
        return read()
    except Exception:
        return fallback


def _ages(sql: str, params=()) -> dict[tuple, int]:
    # Ages, not times: the database's clock need not be in the venue's zone.
    return {(r["kind"], str(r["ref"])): int(r["age"]) for r in db.query_all(sql, params)}


def result_ages() -> dict[tuple, int]:
    """(scope, ref) -> seconds since that match's latest result entry."""
    return _ages("SELECT scope AS kind, ref, MIN(TIMESTAMPDIFF(SECOND, created_at, NOW())) AS age "
                 "FROM lan_result_audit WHERE edition=%s GROUP BY scope, ref", (edition(),))


def call_ages() -> dict[tuple, int]:
    """(scope, ref) -> seconds since staff last gave the match a server."""
    found = _ages("SELECT action AS kind, target AS ref, "
                  "MIN(TIMESTAMPDIFF(SECOND, `at`, NOW())) AS age FROM lan_admin_audit "
                  "WHERE action IN ('schedule_station', 'bracket_station') "
                  "AND new_value IS NOT NULL GROUP BY action, target")
    return {(kind.removesuffix("_station"), ref.split(":", 1)[-1]): age
            for (kind, ref), age in found.items()}


def _at(day, minutes: int, tz):
    midnight = _dtm.datetime.combine(day, _dtm.time())
    return (midnight + _dtm.timedelta(minutes=minutes)).replace(tzinfo=tz)


def _entry(kind: str, ref, m: dict, start, minutes: int) -> dict:
    return {"kind": kind, "ref": str(ref), "row": m, "start": start, "minutes": minutes,
            "teams": {m["team_a_id"], m["team_b_id"]}}


def _group(days, tz) -> list[dict]:
    matches = sched.get_matches()
    if not matches:
        return []
    plan = sched.slot_plan()
    st, rt = sched.slot_times(plan=plan), sched.round_times(plan=plan)
    chosen = sched.round_days(days)
    out = []
    for m in matches:
        label = sched.match_time(plan, st, rt, m["round"], m.get("a_seed"), m.get("b_seed"))
        span = sched.label_span(label)
        if span:
            day = sched.round_day(m["round"], days, chosen)
            out.append(_entry(GROUP, m["id"], m, _at(day, span[0], tz), span[1] - span[0]))
    return out


def _playoffs(days, tz, undrawn: bool = False) -> list[dict]:
    """Series with both teams known, or every series with `undrawn`. One with a map already reported is kept even
    when the edition has no dates to time it by."""
    rows = [r for r in bkt.get_bracket() if undrawn or (r["team_a_id"] and r["team_b_id"])]
    if not rows:
        return []
    layout = bkt.active_layout()
    best_of = {m["key"]: m["best_of"] for m in layout["matches"]}
    out = []
    for r in rows:
        at = sched.night_minutes(layout["times"].get(r["mkey"]))
        start = None
        if days is not None and at is not None:
            day = days.playoffs + _dtm.timedelta(days=bkt.day_offset(r["mkey"], layout))
            start = _at(day, at, tz)
        if start or r["status"] == "live":
            out.append(_entry(PLAYOFF, r["mkey"], r, start,
                              60 * best_of.get(r["mkey"], bkt.BEST_OF)))
    return out


def playing(entries: list[dict], now, results: dict, calls: dict) -> list[dict]:
    """The entries under way at `now`, in timetable order.

    A match is under way once its scheduled start has passed and neither team has
    an earlier match still open, until its result is in. A late one is timed from
    whatever held it up: its server call, or its teams' last result. It stops
    counting OVERRUN_MINUTES past its slot, or once either team has played on."""
    def ago(ages, e):
        age = ages.get((e["kind"], e["ref"]))
        return None if age is None else now - _dtm.timedelta(seconds=age)

    entries = sorted(entries, key=lambda e: e["start"] or now)
    out, waiting, freed = [], set(), {}
    for i, e in enumerate(entries):
        row, teams = e["row"], e["teams"]
        if row["status"] == "final":
            done = ago(results, e)
            for t in teams if done else ():
                freed[t] = max(freed.get(t, done), done)
            continue
        # A forfeit is written for games still to come, so only a score shows a team moved on.
        if any(x["row"]["status"] == "final" and x["row"]["score_a"] is not None
               and x["teams"] & teams for x in entries[i + 1:]):
            continue
        reported = row["status"] == "live"   # a series with a map already played
        if not reported and (e["start"] > now or teams & waiting):
            waiting |= teams
            continue
        since = [e["start"], ago(calls, e), ago(results, e) if reported else None,
                 *(freed.get(t) for t in teams)]
        latest = max((s for s in since if s), default=now)
        if now < latest + _dtm.timedelta(minutes=e["minutes"] + OVERRUN_MINUTES):
            waiting |= teams
            out.append(e)
    return out


def current(now=None) -> list[dict]:
    """What is under way right now. Until the edition has dates only a series with a
    map reported counts: a clock time with no day cannot say a match has started."""
    from . import ics
    days = _safe(ics.days, None)
    tz = common.event_tz()
    now = now or _dtm.datetime.now(_dtm.timezone.utc)
    entries = (_safe(lambda: _group(days, tz), []) if days else []) + _safe(lambda: _playoffs(days, tz), [])
    if not entries:
        return []
    return playing(entries, now, _safe(result_ages, {}), _safe(call_ages, {}))
