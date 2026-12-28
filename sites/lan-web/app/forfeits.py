"""A match decided without being played: a forfeit, or a team that did not show.

It is a result with a winner and no score, so it counts as a win and a loss
and moves nobody's score differential. Only staff record one. Which of the two
it was is kept in the result log; the match row itself carries no extra column."""
from __future__ import annotations

from . import db
from .config import edition

KINDS = {"forfeit": "Forfeit", "noshow": "No-show"}


def is_forfeit(row: dict) -> bool:
    """A final result with a winner and no score on either side."""
    return (row.get("status") == "final" and bool(row.get("winner_team_id"))
            and row.get("score_a") is None and row.get("score_b") is None)


def kinds(scope: str) -> dict[str, str]:
    """{ref: 'forfeit' | 'noshow'} from the newest result-log row of each match.
    Empty on any failure: the label then falls back to "Forfeit"."""
    try:
        rows = db.query_all(
            "SELECT a.ref, a.action FROM lan_result_audit a "
            "JOIN (SELECT ref, MAX(id) AS id FROM lan_result_audit WHERE edition=%s AND scope=%s "
            "GROUP BY ref) l ON l.id = a.id", (edition(), scope)) or []
    except Exception:
        return {}
    return {str(r["ref"]): r["action"] for r in rows if r["action"] in KINDS}


def label(row: dict, ref, known: dict[str, str]) -> str:
    """'Forfeit', 'No-show', or '' for a match that was played or is not final."""
    if not is_forfeit(row):
        return ""
    return KINDS[known.get(str(ref), "forfeit")]


def winner_of(row: dict, side: str) -> int:
    if side not in ("a", "b"):
        raise ValueError("Pick the team that gets the win.")
    return row["team_a_id"] if side == "a" else row["team_b_id"]
