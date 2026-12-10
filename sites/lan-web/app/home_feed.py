"""What the static home page reads to show who has entered and what was posted:
the running edition's listed teams and places taken, and its latest news.

Nothing here is new to a visitor. The teams and counts are what /teams prints and
the news is what /announcements prints; rosters, captains and anything staff-only
stay off it, so the answer is the same for everyone and safe to share-cache."""
from __future__ import annotations

import threading
import time

from . import announcements, db, registration
from .config import edition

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


def build() -> dict:
    """One fresh read. Raises on a DB failure; the route turns that into a 503."""
    taken = registration.team_count()
    cap = registration.terms().team_cap
    return {
        "edition": edition(),
        # Same definitions as /teams: places count every registered team,
        # waiting ones too, because the cap does; only approved teams are listed.
        "taken": taken,
        "cap": cap,
        "left": max(cap - taken, 0) if cap else None,
        "pending": registration.pending_count(),
        "teams": _listed_teams(),
        "news": _news(),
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
