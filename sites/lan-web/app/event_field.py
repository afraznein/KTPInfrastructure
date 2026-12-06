"""Which of this edition's teams take part in the event.

A registration awaiting approval is not in the field. Once the running
edition's Saturday schedule is drawn, the field is the teams it holds, whatever
their approval state: un-approving a team never reshapes a draw other teams play
to, and a team approved after the draw is not ranked or seeded on games it never
played."""
from __future__ import annotations

from .config import edition
from .registration import PUBLIC_TEAMS

_SCHEDULED = "id IN (SELECT team_a_id FROM lan_schedule UNION SELECT team_b_id FROM lan_schedule)"
_EDITION_DRAWN = ("EXISTS (SELECT 1 FROM lan_schedule fm JOIN lan_teams ft ON ft.id = fm.team_a_id "
                  "WHERE ft.edition=%s)")
FIELD_TEAMS = (f"((({PUBLIC_TEAMS}) AND NOT {_EDITION_DRAWN}) "
               f"OR (edition=%s AND {_SCHEDULED}))")


# Counted the way the teams page counts a roster, so the badge and the gate agree.
_FULL_ROSTER = ("(SELECT COUNT(*) FROM lan_players fp WHERE fp.team_id = lan_teams.id "
                "AND fp.edition = lan_teams.edition) >= %s")


def seedable() -> tuple[str, tuple]:
    """Public teams with at least the minimum roster: the teams seeding ranks and
    a new draw takes. For FROM lan_teams, unaliased."""
    from .registration import min_roster
    need = min_roster()
    if need <= 0:
        return f"({PUBLIC_TEAMS})", (edition(),)
    return f"(({PUBLIC_TEAMS}) AND {_FULL_ROSTER})", (edition(), need)


def where(scheduled: bool = True) -> tuple[str, tuple]:
    """A WHERE clause and its params. scheduled=False is for building a new
    field (seeding poll, a fresh draw), which only public teams may enter."""
    if scheduled:
        return FIELD_TEAMS, (edition(), edition(), edition())
    return f"({PUBLIC_TEAMS})", (edition(),)


# A schedule row's teams are its edition's, so joining them answers the same as
# lan_schedule.edition; an earlier edition's rows stay in the table either way.
_DRAWN = ("SELECT 1 AS drawn FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id "
          "WHERE t.edition=%s LIMIT 1")


def schedule_drawn() -> bool:
    """Whether the running edition has a Saturday schedule of its own. Until it
    does, the event-weekend pages hold only earlier editions' results."""
    from . import db
    return db.query_one(_DRAWN, (edition(),)) is not None
