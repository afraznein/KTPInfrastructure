"""Station board data access. Table-missing returns empty (pre-migration safe)."""
from __future__ import annotations

import re

# Only a fallback: the seat total staff set on /admin/terms (or LAN_SEATS) wins.
VENUE_PCS = 90
PLAYERS_PER_SIDE = 6
DOWN = "down"


def match_capacity(pcs: int = VENUE_PCS, per_side: int = PLAYERS_PER_SIDE) -> int:
    """Matches the venue's PCs can seat at once — every player sits at a PC."""
    return pcs // (2 * per_side)


def server_count() -> int | None:
    """The running edition's game servers, from its record; None while unset."""
    from . import terms
    from .config import edition
    try:
        return terms.edition_record(edition()).server_count or None
    except Exception:
        return None


def venue_pcs() -> int:
    """The edition's seat total as staff set it in the terms, else LAN_SEATS, else VENUE_PCS."""
    from . import registration
    try:
        return registration.terms().seats or VENUE_PCS
    except Exception:
        return VENUE_PCS


def seat_capacity() -> int:
    """Matches the edition's seat total can hold at once, ignoring servers: a what-if's size."""
    return match_capacity(venue_pcs())


def capacity() -> int:
    """Matches that can run at once: one per game server, never more than the PCs seat."""
    pcs = seat_capacity()
    servers = server_count()
    return min(servers, pcs) if servers else pcs


def picked(raw) -> int | None:
    """The server number a staff form sent, None for the blank choice. Anything else
    raises: reading a typo as blank would take the match off its server."""
    from . import parse
    text = (raw or "").strip()
    if not text:
        return None
    known = Choices()
    n = parse.as_int(text)
    if n is not None and n in known.down:
        raise ValueError(f"Server {n} is marked down on the Servers page. Pick another, or none.")
    if n not in known.usable:
        listed = ", ".join(map(str, known.usable)) or "none are usable"
        raise ValueError(f"Pick a server from the Servers page ({listed}), or none.")
    return n


def number(row: dict, place: int) -> int:
    """The server number a board row stands for, as schedule and bracket matches
    store it: the last number in its name, else its place on the board."""
    found = re.findall(r"\d+", row.get("label") or "")
    return int(found[-1]) if found else place


class Choices:
    """The servers a match may be given: the ones on the Servers page that are not down.
    Until staff list any, the numbers the edition's server count gives."""

    def __init__(self):
        rows = get_stations()
        self.listed = bool(rows)
        up = {number(r, i) for i, r in enumerate(rows, 1) if r.get("status") != DOWN}
        self.down = {number(r, i) for i, r in enumerate(rows, 1)} - up
        self.usable = sorted(up) if rows else list(range(1, capacity() + 1))

    def for_match(self, current: int | None) -> list[tuple[int, str]]:
        """The options for one match; a server it holds but could not be given now says why."""
        out = [(n, f"Server {n}") for n in self.usable]
        if current and current not in self.usable:
            why = "down" if current in self.down else "not on the Servers page"
            out.append((current, f"Server {current} ({why})"))
        return sorted(out)


def assigned(shown: dict) -> dict[int, str]:
    """Server number -> "Round 1: Alpha v Bravo", the first match on it with no
    result yet. shown says whether this visitor may see each schedule."""
    from . import bracket, schedule
    out: dict[int, str] = {}
    if shown.get("schedule"):
        for m in sorted(schedule.get_matches(), key=lambda m: (m["round"], m["id"])):
            if m["station"] and m["status"] != "final":
                out.setdefault(m["station"], f"Round {m['round']}: {m['a_name']} v {m['b_name']}")
    if shown.get("bracket"):
        meta = bracket.active_by_key()
        for s in bracket.get_bracket():
            if s["station"] and s["status"] != "final" and s["team_a_id"] and s["team_b_id"]:
                label = meta.get(s["mkey"], {}).get("label", s["mkey"])
                out.setdefault(s["station"], f"{label}: {s['a_name']} v {s['b_name']}")
    return out


def get_stations() -> list[dict]:
    """The running edition's stations."""
    from . import db
    from .config import edition
    try:
        return db.query_all("SELECT * FROM lan_stations WHERE edition=%s ORDER BY sort_order, id",
                            (edition(),))
    except Exception:
        return []
