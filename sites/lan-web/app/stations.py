"""Station board data access. Table-missing returns empty (pre-migration safe)."""
from __future__ import annotations

VENUE_PCS = 108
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


def capacity() -> int:
    """Matches that can run at once: one per game server, never more than the PCs seat."""
    servers = server_count()
    return min(servers, match_capacity()) if servers else match_capacity()


def get_stations() -> list[dict]:
    """The running edition's stations."""
    from . import db
    from .config import edition
    try:
        return db.query_all("SELECT * FROM lan_stations WHERE edition=%s ORDER BY sort_order, id",
                            (edition(),))
    except Exception:
        return []
