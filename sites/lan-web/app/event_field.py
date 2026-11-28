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
