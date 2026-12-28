"""When a team counts as checked in, for the desk, the public board and the run sheet."""
from __future__ import annotations


def team_in(confirmed_at, starters: int, starters_here: int) -> bool:
    """Its captain confirmed it, or every player who is not a substitute is here."""
    return bool(confirmed_at) or (starters > 0 and starters_here >= starters)


def roster_in(team: dict, players: list[dict]) -> bool:
    starters = [p for p in players if not p.get("is_sub")]
    return team_in(team.get("checked_in_at"), len(starters),
                   sum(1 for p in starters if p.get("checked_in_at")))
