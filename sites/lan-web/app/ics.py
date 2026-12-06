"""iCalendar (.ics) feeds for the schedule and per-team match lists.

Times are emitted as floating local time (no TZID) — every attendee is in the
room, so the venue's wall clock is the right reference. Event dates are the LAN
weekend: Saturday group stage 1 Aug 2026, Sunday playoffs 2 Aug 2026."""
from __future__ import annotations

from datetime import datetime

from . import bracket as bkt
from . import schedule as sched

SAT_DATE = "20260801"
SUN_DATE = "20260802"
_STAMP = "20260601T000000Z"
LOC = "TAP Esports Center, Philadelphia"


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


def _event(uid: str, start: str, end: str, summary: str, location: str = LOC, desc: str = "") -> list[str]:
    out = ["BEGIN:VEVENT", f"UID:{uid}@wsdod-lan", f"DTSTAMP:{_STAMP}",
           f"DTSTART:{start}", f"DTEND:{end}", f"SUMMARY:{_esc(summary)}"]
    if desc:
        out.append(f"DESCRIPTION:{_esc(desc)}")
    if location:
        out.append(f"LOCATION:{_esc(location)}")
    out.append("END:VEVENT")
    return out


def _wrap(name: str, events: list[str]) -> str:
    head = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//WSDoD//LAN 2026//EN",
            "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc(name)}"]
    return "\r\n".join(head + events + ["END:VCALENDAR"]) + "\r\n"


def _range(slot: str) -> tuple[str, str]:
    """'12:00 PM – 3:00 PM' -> ('12:00', '15:00')."""
    a, b = slot.replace("–", "-").split("-")
    return _to24(a), _to24(b)


def _sat_round_times() -> dict[int, tuple[str, str]]:
    """Group round -> (start24, end24) parsed from the field's Saturday timetable."""
    return {n: _range(slot) for n, slot in sorted(sched.round_times().items())}


def _sun_dur(best_of: int) -> float:
    """A full hour per map — a best-of-three books three hours."""
    return float(best_of or 1)


def schedule_feed() -> str:
    """One event per Saturday round + per Sunday playoff milestone — overview."""
    ev: list[str] = []
    sat = _sat_round_times()
    for n, (a, b) in sat.items():
        ev += _event(f"sat-r{n}", _dt(SAT_DATE, a), _dt(SAT_DATE, b),
                     f"LAN Saturday — Round {n} (group)")
    for i, (slot, name, _kind) in enumerate(bkt.sunday_timetable(), 1):
        a, b = _range(slot)
        ev += _event(f"sun-b{i}", _dt(SUN_DATE, a), _dt(SUN_DATE, b),
                     f"LAN Sunday — {name}")
    return _wrap("WSDoD LAN 2026 — Schedule", ev)


def team_feed(team_id: int, team_name: str) -> str:
    """Per-match events for one team across both days.

    A public calendar URL has no admin context, so it follows the schedule
    publish gate strictly: matches appear only once staff publish that day's
    schedule/bracket (an empty calendar until then), so subscribers can't scrape
    pairings before they're public."""
    from . import seeding
    ev: list[str] = []
    if seeding.is_published("schedule_sat_published"):
        _sat_events(ev, team_id, team_name)
    if seeding.is_published("schedule_sun_published"):
        _sun_events(ev, team_id, team_name)
    return _wrap(f"WSDoD LAN 2026 — {team_name}", ev)


def _sat_events(ev: list[str], team_id: int, team_name: str) -> None:
    for m in sched.team_schedule(team_id):
        if not m.get("time"):
            continue
        rng = _range(m["time"])
        opp = m.get("opponent") or "TBD"
        where = f"Server {m['station']}" if m.get("station") else LOC
        ev += _event(f"team{team_id}-sat-r{m['round']}", _dt(SAT_DATE, rng[0]), _dt(SAT_DATE, rng[1]),
                     f"{team_name} vs {opp} — R{m['round']}", where,
                     m.get("map") or "")


def _sun_events(ev: list[str], team_id: int, team_name: str) -> None:
    for m in bkt.team_bracket(team_id):
        if not m.get("time"):
            continue
        start = _to24(m["time"])
        dur = _sun_dur(m.get("best_of"))
        opp = m.get("opponent") or "TBD"
        where = f"Server {m['station']}" if m.get("station") else LOC
        ev += _event(f"team{team_id}-{_esc(m['label'])}", _dt(SUN_DATE, start), _dt(SUN_DATE, _plus(start, dur)),
                     f"{team_name} — {m['label']} vs {opp}", where, m.get("map") or "")
