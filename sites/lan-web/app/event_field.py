"""Which of this edition's teams take part in the event.

A registration awaiting approval is not in the field. A team the generated
Saturday schedule already holds stays in it whatever its approval state, so
un-approving or renaming a team never reshapes a draw other teams play to."""
from __future__ import annotations

from .config import edition
from .registration import PUBLIC_TEAMS

_SCHEDULED = "id IN (SELECT team_a_id FROM lan_schedule UNION SELECT team_b_id FROM lan_schedule)"
FIELD_TEAMS = f"(({PUBLIC_TEAMS}) OR (edition=%s AND {_SCHEDULED}))"


def where(scheduled: bool = True) -> tuple[str, tuple]:
    """A WHERE clause and its params. scheduled=False is for building a new
    field (seeding poll, a fresh draw), which only public teams may enter."""
    if scheduled:
        return FIELD_TEAMS, (edition(), edition())
    return f"({PUBLIC_TEAMS})", (edition(),)


# A schedule row belongs to an edition through its teams; lan_schedule has no
# edition of its own, and an earlier edition's rows stay in the table.
_DRAWN = ("SELECT 1 AS drawn FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id "
          "WHERE t.edition=%s LIMIT 1")


def schedule_drawn() -> bool:
    """Whether the running edition has a Saturday schedule of its own. Until it
    does, the event-weekend pages hold only earlier editions' results."""
    from . import db
    return db.query_one(_DRAWN, (edition(),)) is not None
