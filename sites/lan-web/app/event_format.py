"""How an edition's weekend runs: how many group rounds, which day each plays on,
how long a round slot is, unofficial blocks on the timetable, and whether the
first playoff round moves to the night before the playoffs.

Days are offsets from the group day (-1 is the day before, 1 the playoff day)
and times are minutes past midnight, so the edition record's dates place every
block and moving those dates moves the whole weekend. An edition with no entry
in FORMATS runs DEFAULT, the single-day weekend the 2026 event ran.

FORMATS holds an edition's starting point only. Staff change the round count,
slot length and each day's first start on /schedule, kept in lan_settings as
'event_format:<edition>' (see stored()); a round's own day and start are the
per-round picks schedule.py already keeps."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import timedelta

log = logging.getLogger(__name__)
SETTING = "event_format"


def setting_name(key: str) -> str:
    """The lan_settings row holding staff changes for one edition."""
    return f"{SETTING}:{key}"
ROUNDS_MAX = 13


@dataclass(frozen=True)
class Block:
    """A timetable row that is not a group round: kind 'side' is unofficial."""
    day: int
    start: int
    end: int
    label: str
    kind: str = "side"


@dataclass(frozen=True)
class FirstRound:
    """The playoffs' first round (the play-in), played the evening of the group day."""
    start: int
    best_of: int = 3


@dataclass(frozen=True)
class Format:
    # None keeps the field's own count: six, or a round-robin when shorter.
    group_rounds: int | None = None
    slot_minutes: int = 60
    # (round, day offset) for rounds not on the group day.
    round_days: tuple = ()
    # (day offset, first slot start). Empty keeps the hand-kept 2026 timetable.
    day_starts: tuple = ()
    blocks: tuple = ()
    first_round: FirstRound | None = None
    # Minutes between championship rounds on the playoff day.
    playoff_buffer: int = 0
    # A break also names the gap between the group day's last round and the first round.
    dinner_label: str = "Dinner"

    def day_offsets(self) -> set[int]:
        return ({d for _r, d in self.round_days} | {d for d, _s in self.day_starts}
                | {b.day for b in self.blocks})


DEFAULT = Format()

FORMATS = {
    # The 2027 starting point (operator, 2026-12-18): staff move any of it on /schedule.
    "philly-2027": Format(
        group_rounds=7,
        slot_minutes=75,
        round_days=((1, -1), (2, -1)),
        day_starts=((-1, 19 * 60), (0, 12 * 60)),
        blocks=(Block(-1, 13 * 60, 17 * 60 + 30, "Draft tournament (unofficial)"),),
        first_round=FirstRound(start=19 * 60 + 30, best_of=3),
        playoff_buffer=30,
    ),
}


def stored(key: str) -> dict:
    """What staff have changed for this edition: {group_rounds, slot_minutes,
    day_starts: {offset: minutes}}. Unreadable or malformed reads as nothing."""
    from . import seeding
    try:
        raw = json.loads(seeding.get_setting(setting_name(key)) or "{}")
    except Exception as e:
        log.debug("event format unreadable: %s", type(e).__name__)
        return {}
    return raw if isinstance(raw, dict) else {}


def _clean(raw: dict) -> dict:
    out = {}
    rounds = raw.get("group_rounds")
    if isinstance(rounds, int) and not isinstance(rounds, bool) and 1 <= rounds <= ROUNDS_MAX:
        out["group_rounds"] = rounds
    slot = raw.get("slot_minutes")
    if isinstance(slot, int) and not isinstance(slot, bool) and 30 <= slot <= 180 and slot % 15 == 0:
        out["slot_minutes"] = slot
    starts = raw.get("day_starts")
    if isinstance(starts, dict):
        pairs = []
        for k, v in starts.items():
            try:
                off = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 24 * 60:
                pairs.append((off, v))
        if pairs:
            out["day_starts"] = tuple(sorted(pairs))
    return out


def for_edition(key: str | None = None) -> Format:
    """The edition's format, staff changes applied; the running edition's when no key is given."""
    if key is None:
        from .config import edition
        key = edition()
    base = FORMATS.get(key, DEFAULT)
    changes = _clean(stored(key))
    if "day_starts" in changes:
        merged = dict(base.day_starts)
        merged.update(changes["day_starts"])
        changes["day_starts"] = tuple(sorted(merged.items()))
    return replace(base, **changes) if changes else base


def fits(fmt: Format, days) -> bool:
    """Whether the edition's dates hold every day the format uses. A format whose
    Friday no longer exists falls back to DEFAULT rather than inventing a day."""
    if days is None:
        return False
    span = range(-len(days.before), (days.playoffs - days.group).days + 1)
    return all(d in span for d in fmt.day_offsets())


def misfit(days) -> str:
    """What to tell staff when the edition's dates cannot hold its format, else ''."""
    fmt = for_edition()
    if not fmt.day_offsets() or fits(fmt, days):
        return ""
    now = ("Until that is fixed the weekend runs the single-day shape: every group round "
           "on the group day, in one-hour slots")
    if fmt.first_round is not None:
        now += ", and the Play-in as a best-of-one on the playoff day"
    if days is None:
        return f"The edition has no start and end date, so its weekend format has no days to use. {now}."
    span = range(-len(days.before), (days.playoffs - days.group).days + 1)
    missing = sorted(d for d in fmt.day_offsets() if d not in span)
    names = " and ".join(f"{days.group + timedelta(days=d):%A, %B} {(days.group + timedelta(days=d)).day}"
                         for d in missing)
    return (f"The weekend format also needs {names}, which the edition's dates do not include. {now}.")


def current(days=None, ics_days=True) -> Format:
    """The running edition's format where its dates hold it, else DEFAULT.
    The group timetable and the playoffs both read this, so an evening Play-in never
    outlives the timetable it follows. The round count is kept either way."""
    fmt = for_edition()
    if not fmt.day_offsets():
        return fmt
    if days is None and ics_days:
        from . import ics
        try:
            days = ics.days()
        except Exception:
            days = None
    return fmt if fits(fmt, days) else replace(DEFAULT, group_rounds=fmt.group_rounds)
