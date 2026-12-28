"""Staff action log — who ticked, retitled or promoted what.

Separate from audit.py, which records match-result changes and can undo them.
Nothing here is reversible; it exists so an operator decision has a record."""
from __future__ import annotations

from . import db


_INSERT = ("INSERT INTO lan_admin_audit "
           "(actor, actor_name, action, target, old_value, new_value)")


def _values(actor, actor_name, action: str, target=None, old=None, new=None) -> tuple:
    return (int(actor),
            str(actor_name)[:96] if actor_name else None,
            action[:48],
            str(target)[:160] if target else None,
            None if old is None else str(old),
            None if new is None else str(new))


def stmt(actor, actor_name, action: str, target=None, old=None, new=None):
    """The insert as an unexecuted (sql, params), so a caller can run it in the
    same transaction as the mutation it records. Truncates to the column widths
    rather than letting a long label fail the insert and lose the record."""
    params = _values(actor, actor_name, action, target, old, new)
    return f"{_INSERT} VALUES ({','.join(['%s'] * len(params))})", params


def stmt_request(request, action: str, target=None, old=None, new=None):
    """Same, attributed to whoever is signed in on this request."""
    from .auth import SESSION_ID, SESSION_NAME
    return stmt(request.session.get(SESSION_ID), request.session.get(SESSION_NAME),
                action, target, old, new)


def guarded_stmt_request(request, action: str, target, old, new, *,
                         table: str, where: str, where_params=()):
    """The insert as INSERT ... SELECT ... FROM table WHERE where, so the row is
    written only if the guarded state still holds when the transaction runs."""
    from .auth import SESSION_ID, SESSION_NAME
    params = _values(request.session.get(SESSION_ID), request.session.get(SESSION_NAME),
                     action, target, old, new)
    return (f"{_INSERT} SELECT {','.join(['%s'] * len(params))} FROM {table} WHERE {where}",
            (*params, *where_params))


def setting_change(request, action: str, key: str, value) -> None:
    """Write one lan_settings value and the row recording it, in one transaction."""
    from . import seeding
    was = seeding.get_setting(key)
    db.execute_all([seeding.set_setting_stmt(key, value),
                    stmt_request(request, action, f"setting:{key}", was, value)])


def log(actor, actor_name, action: str, target=None, old=None, new=None) -> None:
    """One row per staff decision, on its own. Prefer pairing stmt_request()
    with the mutation through db.execute_all() — this commits separately, so
    the mutation can land without it."""
    db.execute(*stmt(actor, actor_name, action, target, old, new))


def log_request(request, action: str, target=None, old=None, new=None) -> None:
    db.execute(*stmt_request(request, action, target, old, new))


def _filter(action: str = "", target: str = "", exact: bool = False) -> tuple[str, list]:
    """(WHERE clause, params) for the two questions this log gets asked: what
    happened to one thing, and every instance of one kind of decision.

    target is a prefix match, with LIKE's own wildcards escaped — a '%' typed
    into the filter box would otherwise match everything and read as no filter."""
    clauses, params = [], []
    if action:
        clauses.append("action=%s")
        params.append(action[:48])
    if target and exact:
        clauses.append("target=%s")
        params.append(target[:160])
    elif target:
        esc = target[:160].replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        clauses.append("target LIKE %s")
        params.append(esc + "%")
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def recent(limit: int = 50, offset: int = 0, action: str = "", target: str = "",
           exact: bool = False) -> list[dict]:
    """exact matches the whole target: as a prefix, player:12 also finds player:120."""
    where, params = _filter(action, target, exact)
    return db.query_all(
        "SELECT id, actor, actor_name, action, target, old_value, new_value, at "
        f"FROM lan_admin_audit{where} ORDER BY id DESC LIMIT %s OFFSET %s",
        (*params, int(limit), int(offset)),
    )


def all_rows(action: str = "", target: str = "") -> list[dict]:
    """Every row under the page's filter, oldest first, for the export."""
    where, params = _filter(action, target)
    return db.query_all(
        "SELECT id, actor, actor_name, action, target, old_value, new_value, at "
        f"FROM lan_admin_audit{where} ORDER BY id", tuple(params))


def count(action: str = "", target: str = "") -> int:
    where, params = _filter(action, target)
    r = db.query_one(f"SELECT COUNT(*) AS n FROM lan_admin_audit{where}", tuple(params))
    return int(r["n"]) if r else 0


def action_counts() -> list[dict]:
    """Every action present, and how many. `action` is VARCHAR on purpose, so
    the filter's options come from the data rather than a constant that drifts."""
    return db.query_all(
        "SELECT action, COUNT(*) AS n FROM lan_admin_audit GROUP BY action ORDER BY action")


# What each code reads as on the Staff log. The code stays the filter value and
# the cell's title, so ?action= links keep working; a code missing here still
# reads, through label(), as its own words.
LABELS = {
    "announce": "Posted an announcement", "announcement_add": "Added an announcement",
    "announcement_delete": "Deleted an announcement", "announcement_edit": "Edited an announcement",
    "award_add": "Added an award", "award_close": "Closed an award", "award_delete": "Deleted an award",
    "award_rename": "Renamed an award", "award_select": "Picked an award winner",
    "award_staff_vote": "Voted on an award", "award_toggle": "Switched an award on or off",
    "bracket_generate": "Built the playoff bracket", "bracket_regenerate": "Rebuilt the playoff bracket",
    "bracket_reset_upstream": "Reset a later playoff series",
    "bracket_result_after_downstream": "Changed a playoff result after later series",
    "bracket_station": "Set a playoff server", "captain_hand_over": "Handed over captain",
    "checkin_close": "Closed check-in", "checkin_draft_pool": "Showed or hid the draft-pool tool",
    "checkin_open": "Opened check-in",
    "checkin_reset": "Cleared all check-ins", "checkin_staff": "Checked a player in",
    "checkin_staff_undo": "Undid a check-in", "demo_delete": "Deleted a demo", "edition_set": "Changed the edition record",
    "featured_server": "Featured a server", "free_agent_place": "Placed a free agent",
    "free_agent_remove": "Removed a free agent", "invite_remove": "Removed an invite",
    "invite_resend": "Made a new invite link", "mappoll_close": "Closed the map-skip poll",
    "mappoll_compute": "Counted the map-skip poll", "mappoll_open": "Opened the map-skip poll",
    "photo_delete": "Deleted a photo", "photo_request_handled": "Handled a photo takedown",
    "placements_clear": "Cleared placements", "placements_set": "Set placements",
    "player_add": "Added a player", "player_alias_add": "Added an alternate SteamID",
    "player_alias_revoke": "Revoked an alternate SteamID", "player_alias_self": "Player changed their alias",
    "player_captain": "Made a player captain", "player_delete": "Removed a player",
    "player_edit": "Edited a player", "player_leave": "Player left a team",
    "player_move": "Moved a player to another team",
    "player_sub": "Changed a player's substitute mark",
    "player_paid": "Marked paid", "player_unpaid": "Marked not paid",
    "player_rebind_discord": "Changed Discord account", "player_rebind_steam": "Changed SteamID",
    "player_steam_self": "Player re-proved their SteamID",
    "player_remove": "Captain removed a player", "poll_close": "Closed the seeding vote",
    "poll_open": "Opened the seeding vote", "publish_flag": "Published or hid a page",
    "result_flag": "Flagged a score", "result_flag_resolve": "Resolved a flagged score",
    "result_forfeit": "Recorded a forfeit", "schedule_generate": "Built the schedule",
    "schedule_result_after_bracket": "Changed a group result after the playoffs began",
    "schedule_round_map": "Set a round's map", "schedule_round_time": "Moved a round's start",
    "schedule_round_day": "Moved a round to another day",
    "schedule_set_format": "Changed the weekend format",
    "schedule_set_draw": "Chose the draw",
    "schedule_station": "Set a group match server", "seeds_compute": "Locked seeds",
    "seeds_set": "Set the seeds by hand",
    "staff_add": "Added staff", "staff_remove": "Removed staff", "staff_row_clear": "Cleared a staff row",
    "station_add": "Added a server", "station_delete": "Deleted a server", "station_edit": "Edited a server",
    "stream_delete": "Deleted a stream", "team_add": "Added a team", "team_approve": "Approved team",
    "team_delete": "Deleted a team", "team_drop": "Dropped a team (forfeits)", "team_return": "Took back a team drop",
    "team_edit": "Edited a team", "team_invite": "Made an invite link for a team",
    "team_refuse": "Refused a team",
    "team_rename_confirm": "Accepted a team rename", "team_rename_reject": "Turned down a team rename",
    "team_unapprove": "Sent a team back", "team_withdraw": "Team withdrew",
    "terms_set": "Changed the registration terms", "veto_reset": "Reset a veto", "veto_undo": "Undid a veto step",
}


def label(action) -> str:
    """The Staff log's words for an action code."""
    code = str(action or "")
    return LABELS.get(code) or code.replace("_", " ").capitalize()
