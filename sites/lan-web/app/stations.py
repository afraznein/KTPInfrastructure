"""Station board data access. Table-missing returns empty (pre-migration safe)."""
from __future__ import annotations

# Only a fallback: the seat total staff set on /admin/terms (or LAN_SEATS) wins.
VENUE_PCS = 90
PLAYERS_PER_SIDE = 6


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
    n = parse.bounded(text, 1, capacity())
    if n is None:
        raise ValueError(f"Pick a server from 1 to {capacity()}, or none.")
    return n


def get_stations() -> list[dict]:
    """The running edition's stations."""
    from . import db
    from .config import edition
    try:
        return db.query_all("SELECT * FROM lan_stations WHERE edition=%s ORDER BY sort_order, id",
                            (edition(),))
    except Exception:
        return []
