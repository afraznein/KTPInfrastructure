"""Ways off a roster in the current edition: a captain withdraws the team,
removes a player or hands the captaincy on, a player leaves.

Each change commits with its row in the staff action log, and the log row is
written only if the thing it describes still exists, so a double submit records
nothing that did not happen. A removed roster row takes its paid mark with it,
so the log row carries that mark."""
from __future__ import annotations

from . import admin_audit, db
from .config import settings


def roster(team_id) -> list[dict]:
    return db.query_all(
        "SELECT id, display_name, steam_id, discord_id, is_captain, paid_at, paid_by "
        "FROM lan_players WHERE team_id=%s AND edition=%s ORDER BY is_captain DESC, display_name",
        (team_id, settings.edition))


def player_note(p: dict) -> str:
    note = f"{p['display_name'] or '?'} / {p['steam_id'] or '-'} / discord {p['discord_id'] or '-'}"
    if p.get("paid_at"):
        note += f" / paid {p['paid_at']} by {p['paid_by'] or '?'}"
    return note


def team_note(team: dict, players: list[dict]) -> str:
    note = f"{team['name'] or '?'} [{team['tag'] or '-'}]"
    return note + "".join(f"\n{player_note(p)}" for p in players)


def in_draw(team_id) -> bool:
    """Seeded, or already in the generated schedule or bracket. Those rows have
    no cascade, and the other teams are playing to them, so staff decide."""
    return db.query_one(
        "SELECT id FROM lan_teams WHERE id=%s AND edition=%s AND seed IS NOT NULL "
        "UNION ALL SELECT id FROM lan_schedule WHERE team_a_id=%s OR team_b_id=%s "
        "UNION ALL SELECT id FROM lan_bracket WHERE team_a_id=%s OR team_b_id=%s LIMIT 1",
        (team_id, settings.edition, team_id, team_id, team_id, team_id)) is not None


def _logged_if(request, action, target, old, new, table, where, params):
    return admin_audit.guarded_stmt_request(request, action, target, old, new,
                                            table=table, where=where, where_params=params)


def withdraw(request, team: dict) -> None:
    """Deletes the team; its players, invites and seeding ballots cascade, which
    frees every player to register elsewhere. Staff's own team delete does the same."""
    where, params = "id=%s AND edition=%s", (team["id"], settings.edition)
    db.execute_all([
        _logged_if(request, "team_withdraw", f"team:{team['id']}",
                   team_note(team, roster(team["id"])), None, "lan_teams", where, params),
        (f"DELETE FROM lan_teams WHERE {where}", params),
    ])


def leave(request, player: dict) -> None:
    where = "id=%s AND edition=%s AND is_captain=0"
    params = (player["id"], settings.edition)
    db.execute_all([
        _logged_if(request, "player_leave", f"player:{player['id']}",
                   f"team:{player['team_id']} {player_note(player)}", None,
                   "lan_players", where, params),
        (f"DELETE FROM lan_players WHERE {where}", params),
    ])


def remove(request, team_id, player_id) -> dict | None:
    """A captain takes a player off their own roster. Never the captain, never
    another team's or edition's row. Returns the row that was removed, or None."""
    where = "id=%s AND team_id=%s AND edition=%s AND is_captain=0"
    params = (player_id, team_id, settings.edition)
    p = db.query_one("SELECT id, team_id, display_name, steam_id, discord_id, paid_at, paid_by "
                     f"FROM lan_players WHERE {where}", params)
    if p is None:
        return None
    db.execute_all([
        _logged_if(request, "player_remove", f"player:{p['id']}",
                   f"team:{team_id} {player_note(p)}", None, "lan_players", where, params),
        (f"DELETE FROM lan_players WHERE {where}", params),
    ])
    return p


def hand_over(request, team_id, outgoing: dict, incoming: dict) -> None:
    """One statement over the whole roster, so the team ends with exactly one
    captain even if two hand-overs race. The update only lands if the incoming
    player is still on the team when it runs, so a leave that raced it cannot
    leave the team with no captain."""
    ed = settings.edition
    seated = ("id=%s AND team_id=%s AND edition=%s AND discord_id IS NOT NULL",
              (incoming["id"], team_id, ed))
    # MySQL refuses an UPDATE that reads its own table unless the read is a
    # derived table it must materialize; the COUNT forces that.
    still_here = ("EXISTS (SELECT 1 FROM (SELECT COUNT(*) AS n FROM lan_players "
                  f"WHERE {seated[0]}) inc WHERE inc.n > 0)")
    db.execute_all([
        _logged_if(request, "captain_hand_over", f"team:{team_id}",
                   outgoing["display_name"], incoming["display_name"], "lan_players",
                   f"{seated[0]} AND is_captain=0", seated[1]),
        ("UPDATE lan_players SET is_captain = CASE WHEN id=%s THEN 1 ELSE 0 END "
         f"WHERE team_id=%s AND edition=%s AND {still_here}",
         (incoming["id"], team_id, ed, *seated[1])),
    ])
