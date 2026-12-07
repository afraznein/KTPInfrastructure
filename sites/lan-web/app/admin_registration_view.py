"""Display helpers for the staff registration page: readable times, a name for
a Discord id, and the search and filter."""
from __future__ import annotations

import datetime

SHOWS = ("all", "pending", "approved", "unpaid")
REASON_MAX = 200


def when(v) -> str:
    """'30 Jun 2027, 11:59 PM'. A time that knows its zone is shown on the venue's
    clock with the zone; a database time is shown as stored, since its zone is
    the database session's, not one this code can name."""
    if v is None or v == "":
        return ""
    if isinstance(v, str):
        try:
            v = datetime.datetime.fromisoformat(v)
        except ValueError:
            return v
    if not isinstance(v, datetime.datetime):
        return str(v)
    if v.tzinfo is not None:
        from . import announcements
        return announcements.local_stamp(v)
    day = v.strftime("%d %b %Y").lstrip("0")
    return f"{day}, {v.strftime('%I:%M %p').lstrip('0')}"


DB_CLOCK = ("SELECT @@session.time_zone AS tz, @@system_time_zone AS sys, "
            "TIMESTAMPDIFF(MINUTE, UTC_TIMESTAMP(), NOW()) AS off")


def db_clock() -> str:
    """The zone the database stamps its times in, as the database itself reports
    it, with its offset from UTC right now. Empty when it cannot be read."""
    from . import db
    try:
        row = db.query_one(DB_CLOCK)
        off = int(row["off"])
    except Exception:
        return ""
    tz = str(row.get("tz") or "")
    if tz.upper() == "SYSTEM":
        tz = f"the server's zone ({row.get('sys') or 'unnamed'})"
    h, m = divmod(abs(off), 60)
    return f"{tz}, UTC{'-' if off < 0 else '+'}{h}:{m:02d} at the moment"


def names(teams: list[dict]) -> dict:
    """Discord id -> the name staff know them by, from the rosters on the page."""
    out = {}
    for t in teams:
        for p in t["players"]:
            if p.get("discord_id"):
                out[int(p["discord_id"])] = p.get("discord_name") or p.get("display_name")
    return out


def _matches(t: dict, q: str) -> bool:
    hay = [t.get("name"), t.get("tag"), t.get("pending_name")]
    for p in t["players"]:
        hay += [p.get("display_name"), p.get("discord_name"), p.get("steam_id"),
                str(p.get("discord_id") or "")]
    hay += [i.get("label") for i in t.get("invites", [])]
    return any(q in str(h).casefold() for h in hay if h)


def pick(teams: list[dict], q: str = "", show: str = "all") -> list[dict]:
    """The teams a search and a state filter leave. Run after paid.annotate."""
    q = " ".join((q or "").split()).casefold()[:80]
    out = []
    for t in teams:
        pending = bool(t.get("registered_by")) and not t.get("approved_at")
        if show == "pending" and not pending:
            continue
        if show == "approved" and pending:
            continue
        if show == "unpaid" and not (t.get("fee") or {}).get("unpaid"):
            continue
        if q and not _matches(t, q):
            continue
        out.append(t)
    return out
