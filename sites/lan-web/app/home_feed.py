"""What the static home page reads to show who has entered and what was posted:
the running edition's listed teams and places taken, and its latest news.

Nothing here is new to a visitor. The teams and counts are what /teams prints and
the news is what /announcements prints; rosters, captains and anything staff-only
stay off it, so the answer is the same for everyone and safe to share-cache."""
from __future__ import annotations

import datetime
import logging
import re
import threading
import time

from . import announcements, common, config, db, registration
from . import terms as terms_mod
from .config import edition

log = logging.getLogger(__name__)

NEWS_MAX = 3
# How long one answer is reused in-process. A staff approval or a new post shows
# within this plus the browser's max-age; the home page needs no fresher than that.
TTL_SECONDS = 30

_lock = threading.Lock()
_held: dict[str, tuple[float, dict]] = {}


def _listed_teams() -> list[dict]:
    """The /teams cards' teams, in the same order, names only."""
    return db.query_all(
        f"SELECT id, name, tag FROM lan_teams WHERE {registration.PUBLIC_TEAMS} "
        "ORDER BY COALESCE(seed, 999), name", (edition(),))


def _news() -> list[dict]:
    rows = db.query_all(
        "SELECT id, title, posted_at FROM lan_announcements "
        "WHERE edition=%s ORDER BY posted_at DESC, id DESC LIMIT %s",
        (edition(), NEWS_MAX))
    out = []
    for r in rows:
        stamp = announcements.local_stamp(r["posted_at"])
        out.append({"id": r["id"], "title": r["title"],
                    "date": stamp.split(",", 1)[0]})
    return out


def date_span(first: datetime.date | None, last: datetime.date | None) -> str | None:
    """'16–18 July 2027', or the months and years spelled out where they differ."""
    if not first:
        return None
    last = last if last and last >= first else first
    day = lambda d, month=True, year=True: " ".join(
        [str(d.day)] + ([d.strftime("%B")] if month else []) + ([str(d.year)] if year else []))
    if first == last:
        return day(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day}–{day(last)}"
    if first.year == last.year:
        return f"{day(first, year=False)} – {day(last)}"
    return f"{day(first)} – {day(last)}"


def address_after(name: str, address: str) -> str:
    """The address without leading parts the venue name already says, so the
    two side by side never print the same place twice."""
    said = name.casefold()
    rest = address.strip()
    while rest:
        m = re.match(r"\s*([^,:]+?)\s*(?:[,:]\s*|$)", rest)
        if not m or not re.search(rf"(?<!\w){re.escape(m.group(1).casefold())}(?!\w)", said):
            break
        rest = rest[m.end():]
    return rest


def _event() -> dict:
    """The facts staff set on the Edition and terms pages that the home page
    states. Unset is None, so the page keeps its built text for that fact."""
    ed = terms_mod.edition_record(edition())
    t = registration.terms()
    try:
        closes = registration.closes_at(t)
    except ValueError:
        closes = None
    tz = common.event_tz(ed.timezone or getattr(config.settings, "timezone", ""))
    local_close = closes.astimezone(tz) if closes else None
    venue = ed.venue_name.strip()
    from . import weekend
    return {
        "dates": date_span(ed.starts_on, ed.ends_on),
        "starts_on": ed.starts_on.isoformat() if ed.starts_on else None,
        "ends_on": (ed.ends_on or ed.starts_on).isoformat() if ed.starts_on else None,
        "first_match": weekend.first_match_line() or None,
        "venue": venue or None,
        "address": address_after(venue, ed.venue_address) or None,
        "entry_fee": t.entry_fee.strip() or None,
        "closes_at": closes.isoformat() if closes else None,
        "closes": date_span(local_close.date(), None) if local_close else None,
        "roster_max": t.roster_max,
    }


# The home page's timeline, in order. "done" is every step behind us.
STAGES = ("registration", "field", "group", "playoffs", "done")


def _now(now=None) -> dict:
    """Whether sign-ups are open, the header's phase, and the timeline step we are
    at. Unknown is None, so the page keeps its built text."""
    from . import ics, templating
    try:
        is_open = bool(registration.status()["open"])
        phase = templating.event_phase(now)
        stage = "registration" if is_open else "field"
        if phase == "results":
            stage = "done"
        elif phase == "event":
            now = now or datetime.datetime.now(datetime.timezone.utc)
            days = ics.days()
            stage = "playoffs" if days and now.astimezone(common.event_tz()).date() >= days.playoffs else "group"
        return {"registration_open": is_open, "phase": phase, "stage": stage}
    except Exception as e:
        log.warning("home feed phase unreadable: %s", type(e).__name__)
        return {"registration_open": None, "phase": None, "stage": None}


def _event_or_none() -> dict | None:
    """The event facts, or None when they cannot be read: the page then keeps its
    built text, and the teams and news still answer."""
    try:
        return _event()
    except Exception as e:
        log.warning("home feed event facts unreadable: %s", type(e).__name__)
        return None


def build() -> dict:
    """One fresh read. Raises on a DB failure; the route turns that into a 503."""
    taken = registration.team_count()
    cap = registration.terms().team_cap
    return {
        "edition": edition(),
        # Same definitions as /teams: a place is held by every team but a sent-back
        # one; only approved teams are listed.
        # Staff may add teams past the cap; "15 of 14 taken" would read as a mistake.
        "taken": min(taken, cap) if cap else taken,
        "cap": cap,
        "left": max(cap - taken, 0) if cap else None,
        "pending": registration.pending_count(),
        "teams": _listed_teams(),
        "news": _news(),
        "event": _event_or_none(),
        **_now(),
    }


def snapshot(now: float | None = None) -> dict:
    """build(), reused for TTL_SECONDS per edition. A failed read is not held,
    so the next request tries again."""
    now = time.monotonic() if now is None else now
    key = edition()
    with _lock:
        hit = _held.get(key)
        if hit and now - hit[0] < TTL_SECONDS:
            return hit[1]
    data = build()
    with _lock:
        _held[key] = (now, data)
    return data


def forget() -> None:
    with _lock:
        _held.clear()
