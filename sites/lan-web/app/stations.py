"""Station board data access. Table-missing returns empty (pre-migration safe)."""
from __future__ import annotations

VENUE_PCS = 108
PLAYERS_PER_SIDE = 6


def match_capacity(pcs: int = VENUE_PCS, per_side: int = PLAYERS_PER_SIDE) -> int:
    """Matches the venue can run at once — every player sits at a PC."""
    return pcs // (2 * per_side)


def get_stations() -> list[dict]:
    """The running edition's stations."""
    from . import db
    from .config import edition
    try:
        return db.query_all("SELECT * FROM lan_stations WHERE edition=%s ORDER BY sort_order, id",
                            (edition(),))
    except Exception:
        return []
