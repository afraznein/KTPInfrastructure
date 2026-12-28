"""Display helpers for the staff registration page: readable times, a name for
a Discord id, and the search and filter."""
from __future__ import annotations

import datetime
from urllib.parse import urlencode

SHOWS = ("all", "pending", "approved", "unpaid")
REASON_MAX = 200
RESULT = "reg_result"
SHOW_LABELS = {"all": "All teams", "pending": "Waiting for approval", "approved": "Approved",
               "unpaid": "With players not paid"}


def shows(fee_on: bool) -> tuple:
    """The filters on offer. "Not paid" means nothing until an entry fee is set."""
    return SHOWS if fee_on else tuple(s for s in SHOWS if s != "unpaid")


def say(session, text: str, ok: bool = True, team: int | None = None) -> None:
    """The one result line the next page load shows, and the team it was about."""
    session[RESULT] = {"text": text[:300], "ok": bool(ok), "team": team}


def back_url(base: str, form=None, anchor: str = "") -> str:
    """The staff page with the search and filter the form carried, and the row acted on."""
    keep = []
    if form is not None:
        show = form.get("show") or ""
        if show in SHOWS and show != "all":
            keep.append(("show", show))
        q = " ".join(str(form.get("q") or "").split())[:80]
        if q:
            keep.append(("q", q))
    url = base + ("?" + urlencode(keep) if keep else "")
    return url + (f"#{anchor}" if anchor else "")


def waiting(t: dict) -> bool:
    """Registered and undecided: a refused team has had its answer."""
    return bool(t.get("registered_by")) and not t.get("approved_at") and t.get("refused") is None


def flags(t: dict, history: dict) -> list[str]:
    """What changes an approval decision, said once on the team's first line."""
    from . import roster_history
    out = []
    hp = history.get("players") or {}
    rows = [hp.get(roster_history.id64_of(p["steam_id"])) for p in t["players"] if p.get("steam_id")]
    susp = sum(1 for h in rows if h and roster_history.suspended(h.get("league")))
    if susp:
        out.append(f"{susp} suspended in the league")
    typed = sum(1 for p in t["players"] if p.get("steam_id") and not p.get("steam_verified_at"))
    if typed:
        out.append(f"{typed} SteamID{'' if typed == 1 else 's'} typed, not proven")
    if any(h is not None and h.get("league") is None for h in rows):
        out.append("league could not be read")
    return out


def groups(teams: list[dict]) -> dict:
    """Waiting teams first (oldest first, as the query sorts them), then approved,
    staff-added and refused. Renames asked for on a team not waiting are queued too."""
    out = {"waiting": [], "approved": [], "staff": [], "refused": [], "renames": []}
    for t in teams:
        if waiting(t):
            out["waiting"].append(t)
            continue
        if t.get("refused") is not None:
            out["refused"].append(t)
            continue
        out["approved" if t.get("registered_by") else "staff"].append(t)
        if t.get("pending_name") is not None:
            out["renames"].append(t)
    return out


def counts(teams: list[dict]) -> dict:
    w = sum(1 for t in teams if waiting(t))
    a = sum(1 for t in teams if t.get("registered_by") and t.get("approved_at"))
    b = sum(1 for t in teams if waiting(t) and t.get("sent_back"))
    r = sum(1 for t in teams if t.get("refused") is not None)
    return {"teams": len(teams), "waiting": w, "approved": a, "staff": len(teams) - w - a - r,
            "sent_back": b, "refused": r}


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
        if show == "pending" and not waiting(t):
            continue
        if show == "approved" and t.get("registered_by") and not t.get("approved_at"):
            continue
        if show == "unpaid" and not (t.get("fee") or {}).get("unpaid"):
            continue
        if q and not _matches(t, q):
            continue
        out.append(t)
    return out
