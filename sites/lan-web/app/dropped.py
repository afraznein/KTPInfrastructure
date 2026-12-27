"""Teams staff marked as dropped, and the forfeits that follow from it.

A dropped team keeps its results, its place in the standings and the seed it
earned; every match it has not played goes to its opponent. The Staff log is the
only record: the newest of a team's drop and return rows is where it stands."""
from __future__ import annotations

import logging
from types import SimpleNamespace

from . import bracket, db
from . import schedule as sched

log = logging.getLogger(__name__)


def teams() -> dict[int, dict]:
    """{team id: the Staff log row that dropped it}."""
    out: dict[int, dict] = {}
    for r in db.query_all("SELECT target, action, actor, actor_name FROM lan_admin_audit "
                          "WHERE action IN ('team_drop', 'team_return') ORDER BY id") or []:
        tid = str(r.get("target") or "").removeprefix("team:")
        if tid.isdigit():
            out.pop(int(tid), None)
            if r["action"] == "team_drop":
                out[int(tid)] = r
    return out


def _other_side(row: dict, team_id: int) -> str:
    return "b" if row["team_a_id"] == team_id else "a"


def forfeit_group(team_id: int, request) -> int:
    """Every unplayed group match of the team goes to its opponent."""
    left = [m for m in sched.get_matches()
            if m["status"] != "final" and team_id in (m["team_a_id"], m["team_b_id"])]
    for m in left:
        sched.record_forfeit(m["id"], _other_side(m, team_id), "forfeit", request)
    return len(left)


def settle(gone: dict[int, dict] | None = None) -> dict[int, int]:
    """Forfeit every unplayed series a dropped team is drawn into, once its opponent
    is known; {team id: series}. A forfeit can seat a dropped team again, so the
    bracket is re-read until none is left. Logged under whoever dropped the team."""
    gone = teams() if gone is None else gone
    done: dict[int, int] = {}
    if not gone:
        return done
    for _ in range(len(bracket.get_bracket()) + 1):
        due = next(((r, t) for r in bracket.get_bracket()
                    if r["status"] != "final" and r["team_a_id"] and r["team_b_id"]
                    for t in (r["team_a_id"], r["team_b_id"]) if t in gone), None)
        if due is None:
            break
        row, team_id = due
        by = gone[team_id]
        bracket.record_forfeit(row["mkey"], _other_side(row, team_id), "forfeit",
                               SimpleNamespace(session={"discord_id": by["actor"],
                                                        "discord_name": by["actor_name"]}))
        done[team_id] = done.get(team_id, 0) + 1
    return done


def settle_quietly() -> None:
    """settle() after a result that is already saved: a failure is logged, not shown
    to the captain whose report went through. The next result tries again."""
    try:
        settle()
    except Exception:
        log.exception("dropped teams' series were not forfeited")
