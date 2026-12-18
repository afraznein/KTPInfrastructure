"""iCalendar (.ics) feeds for the schedule and per-team match lists.

Times are emitted as floating local time (no TZID) — every attendee is in the
room, so the venue's wall clock is the right reference. The dates, name and
venue come from the edition record: group play on the day before the last
unless the edition's format or staff put a round on an earlier day, playoffs on
the last (an evening Play-in on the day before), and any earlier day (a Friday)
as an all-day entry. With
no dates recorded there is no calendar to give, and the feeds say so."""
from __future__ import annotations

import datetime as _dtm
from dataclasses import dataclass
from datetime import datetime

from . import bracket as bkt
from . import schedule as sched

_STAMP = "20260601T000000Z"


@dataclass(frozen=True)
class Days:
    edition: str
    name: str
    location: str
    group: _dtm.date
    playoffs: _dtm.date
    before: tuple  # days ahead of group play, e.g. the Friday


def days() -> Days | None:
    """The running edition's event days, or None until its record has both dates."""
    from . import config, terms
    ed = terms.edition_record(config.edition())
    if not ed.starts_on or not ed.ends_on or ed.ends_on < ed.starts_on:
        return None
    group = max(ed.starts_on, ed.ends_on - _dtm.timedelta(days=1))
    before = tuple(ed.starts_on + _dtm.timedelta(days=i) for i in range((group - ed.starts_on).days))
    where = ", ".join(x for x in (ed.venue_name, ed.venue_address) if x)
    return Days(ed.key, config.edition_name(), where, group, ed.ends_on, before)


def _ymd(d: _dtm.date) -> str:
    return d.strftime("%Y%m%d")


def _day(d: _dtm.date) -> str:
    return d.strftime("%A")


def _title(name: str) -> str:
    return name if name.lower().startswith("wsdod") else f"WSDoD {name}"


def _esc(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _dt(date: str, hhmm: str) -> str:
    h, m = hhmm.split(":")
    return f"{date}T{int(h):02d}{int(m):02d}00"


def _to24(label: str) -> str:
    """'1:30 PM' -> '13:30'."""
    return datetime.strptime(label.strip(), "%I:%M %p").strftime("%H:%M")


def _plus(hhmm: str, hours: float) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    total = h * 60 + m + int(round(hours * 60))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def _event(uid: str, start: str, end: str, summary: str, location: str = "", desc: str = "",
           all_day: bool = False) -> list[str]:
    kind = ";VALUE=DATE" if all_day else ""
    out = ["BEGIN:VEVENT", f"UID:{uid}@wsdod-lan", f"DTSTAMP:{_STAMP}",
           f"DTSTART{kind}:{start}", f"DTEND{kind}:{end}", f"SUMMARY:{_esc(summary)}"]
    if desc:
        out.append(f"DESCRIPTION:{_esc(desc)}")
    if location:
        out.append(f"LOCATION:{_esc(location)}")
    out.append("END:VEVENT")
    return out


def _wrap(name: str, events: list[str]) -> str:
    # A subscribed calendar re-reads the feed on this interval, so new pairings and times reach it.
    head = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//WSDoD//LAN//EN",
            "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc(name)}",
            "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"]
    return "\r\n".join(head + events + ["END:VCALENDAR"]) + "\r\n"


def _range(slot: str) -> tuple[str, str]:
    """'12:00 PM – 3:00 PM' -> ('12:00', '15:00')."""
    a, b = slot.replace("–", "-").split("-")
    return _to24(a), _to24(b)


def _sat_round_times() -> dict[int, tuple[str, str]]:
    """Group round -> (start24, end24) parsed from the field's group-day timetable."""
    return {n: _range(slot) for n, slot in sorted(sched.round_times().items())}


def _sun_dur(best_of: int) -> float:
    """A full hour per map — a best-of-three books three hours."""
    return float(best_of or 1)


def schedule_feed() -> str | None:
    """One event per group round + per playoff milestone — overview. None until dated."""
    d = days()
    if d is None:
        return None
    ev: list[str] = []
    for day in d.before:
        ev += _event(f"{d.edition}-day-{_ymd(day)}", _ymd(day), _ymd(day + _dtm.timedelta(days=1)),
                     f"{_title(d.name)} — {_day(day)}", d.location, all_day=True)
    p = _ymd(d.playoffs)
    chosen = sched.round_days(d)
    for n, (a, b) in _sat_round_times().items():
        day = chosen.get(n, d.group)
        ev += _event(f"{d.edition}-sat-r{n}", _dt(_ymd(day), a), _dt(_ymd(day), b),
                     f"{_day(day)} — Round {n} (group)", d.location)
    for i, (slot, name, _kind) in enumerate(bkt.sunday_timetable(), 1):
        a, b = _range(slot)
        ev += _event(f"{d.edition}-sun-b{i}", _dt(p, a), _dt(p, b),
                     f"{_day(d.playoffs)} — {name}", d.location)
    eve = d.playoffs - _dtm.timedelta(days=1)
    for i, (a, b, name) in enumerate(bkt.eve_rows(), 1):
        ev += _event(f"{d.edition}-eve-b{i}", _dt(_ymd(eve), _hhmm(a)), _dt(_ymd(eve), _hhmm(b)),
                     f"{_day(eve)} — {name}", d.location)
    from . import event_format
    for i, blk in enumerate(event_format.current(d).blocks, 1):
        day = d.group + _dtm.timedelta(days=blk.day)
        ev += _event(f"{d.edition}-block{i}", _dt(_ymd(day), _hhmm(blk.start)),
                     _dt(_ymd(day), _hhmm(blk.end)), f"{_day(day)} — {blk.label}", d.location)
    return _wrap(f"{_title(d.name)} — Schedule", ev)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def team_feed(team_id: int, team_name: str) -> str | None:
    """Per-match events for one team across both match days. None until dated.

    A public calendar URL has no admin context, so it follows the schedule
    publish gate strictly: matches appear only once staff publish that day's
    schedule/bracket (an empty calendar until then), so subscribers can't scrape
    pairings before they're public."""
    from . import seeding
    d = days()
    if d is None:
        return None
    ev: list[str] = []
    if seeding.is_published("schedule_sat_published"):
        _sat_events(ev, d, team_id, team_name)
    if seeding.is_published("schedule_sun_published"):
        _sun_events(ev, d, team_id, team_name)
    return _wrap(f"{_title(d.name)} — {team_name}", ev)


def _sat_events(ev: list[str], d: Days, team_id: int, team_name: str) -> None:
    for m in sched.team_schedule(team_id):
        if not m.get("time"):
            continue
        g = _ymd(m.get("day") or d.group)
        rng = _range(m["time"])
        opp = m.get("opponent") or "TBD"
        where = f"Server {m['station']}" if m.get("station") else d.location
        ev += _event(f"{d.edition}-team{team_id}-sat-r{m['round']}", _dt(g, rng[0]), _dt(g, rng[1]),
                     f"{team_name} vs {opp} — R{m['round']}", where,
                     m.get("map") or "")


def _sun_events(ev: list[str], d: Days, team_id: int, team_name: str) -> None:
    for m in bkt.team_bracket(team_id):
        if not m.get("time"):
            continue
        p = _ymd(d.playoffs + _dtm.timedelta(days=m.get("day_offset") or 0))
        start = _to24(m["time"])
        dur = _sun_dur(m.get("best_of"))
        opp = m.get("opponent") or m.get("pending") or "TBD"
        where = f"Server {m['station']}" if m.get("station") else d.location
        ev += _event(f"{d.edition}-team{team_id}-{_esc(m['label'])}", _dt(p, start),
                     _dt(p, _plus(start, dur)),
                     f"{team_name} — {m['label']} vs {opp}", where, m.get("map") or "")
