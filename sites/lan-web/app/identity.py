"""Staff fixes to who a roster row is: re-binding a player's Discord account or
SteamID, and an alternate SteamID a player may use for one edition.

steam_map() is the one place lan-web turns a SteamID into a rostered player for
an edition. Anything that credits a SteamID to a player reads it, so a match
played on an alternate credits the registered player rather than a stranger."""
from __future__ import annotations

import csv
import io
import json
import re

from . import admin_audit, db, parse
from .config import settings
from .registration import normalize_steam_id, steam_or_error

REASON_MAX = 255
_BARE_LEGACY = re.compile(r"^\d:[01]:\d+$", re.ASCII)


class Refused(ValueError):
    """The change would break an identity rule; the message says which."""


def steam_key(raw) -> str:
    """One spelling per account: 'Y:Z'. The same key report_build.canonical_steam
    gives a STEAM_0 or STEAM_1 value, so the report roster and this map agree."""
    s = str(raw or "").strip()
    if _BARE_LEGACY.match(s):
        s = "STEAM_" + s
    r = normalize_steam_id(s)
    if r.ok:
        return r.legacy[len("STEAM_0:"):]
    for prefix in ("STEAM_0:", "STEAM_1:"):
        if s.upper().startswith(prefix):
            return s[len(prefix):]
    return s


def steam_map(edition: str) -> dict[str, dict]:
    """steam_key -> the rostered player that SteamID belongs to in this edition.

    Primaries first, so a stale alternate can never take a SteamID away from the
    player registered with it. `alias` is the alternate's own SteamID, or None."""
    players = db.query_all(
        "SELECT p.id, p.steam_id, p.display_name, t.name AS team FROM lan_players p "
        "JOIN lan_teams t ON t.id = p.team_id AND t.edition = p.edition "
        "WHERE p.edition=%s", (edition,))
    out: dict[str, dict] = {}
    by_id = {}
    for p in players:
        entry = {"player_id": p["id"], "name": p["display_name"], "team": p["team"],
                 "steam_id": p["steam_id"], "alias": None}
        by_id[p["id"]] = entry
        if (p["steam_id"] or "").strip():
            out.setdefault(steam_key(p["steam_id"]), entry)
    for a in db.query_all(
            "SELECT player_id, steam_id FROM lan_player_aliases "
            "WHERE edition=%s AND revoked_at IS NULL", (edition,)):
        owner = by_id.get(a["player_id"])
        if owner is not None:
            out.setdefault(steam_key(a["steam_id"]), dict(owner, alias=a["steam_id"]))
    return out


def _player(player_id: int) -> dict | None:
    return db.query_one(
        "SELECT p.id, p.team_id, p.display_name, p.discord_id, p.discord_name, p.steam_id, "
        "t.name AS team FROM lan_players p JOIN lan_teams t ON t.id = p.team_id "
        "AND t.edition = p.edition WHERE p.id=%s AND p.edition=%s",
        (player_id, settings.edition))


def player(player_id) -> dict | None:
    """One player in the current edition, with its alternates, or None."""
    p = _player(player_id) if player_id is not None else None
    if p is not None:
        p["aliases"] = aliases(player_id=p["id"])
    return p


def players() -> list[dict]:
    """Every player in the current edition, by team, with live alternates."""
    rows = db.query_all(
        "SELECT p.id, p.team_id, p.display_name, p.discord_id, p.steam_id, t.name AS team "
        "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id AND t.edition = p.edition "
        "WHERE p.edition=%s ORDER BY t.name, p.display_name", (settings.edition,))
    live: dict[int, list[str]] = {}
    for a in aliases():
        if not a["revoked_at"]:
            live.setdefault(a["player_id"], []).append(a["steam_id"])
    for r in rows:
        r["aliases"] = live.get(r["id"], [])
    return rows


def aliases(player_id: int | None = None, edition: str | None = None) -> list[dict]:
    """Every alternate in the edition, revoked ones included, oldest first."""
    sql = ("SELECT a.id, a.edition, a.player_id, a.steam_id, a.reason, a.created_by, "
           "a.created_by_name, a.created_at, a.revoked_at, a.revoked_by, a.revoke_reason, "
           "p.display_name, p.steam_id AS primary_steam_id, t.name AS team "
           "FROM lan_player_aliases a "
           "JOIN lan_players p ON p.id = a.player_id AND p.edition = a.edition "
           "JOIN lan_teams t ON t.id = p.team_id AND t.edition = p.edition "
           "WHERE a.edition=%s")
    params: list = [edition or settings.edition]
    if player_id is not None:
        sql += " AND a.player_id=%s"
        params.append(player_id)
    return db.query_all(sql + " ORDER BY a.id", tuple(params))


def clean_reason(raw) -> str:
    reason = " ".join(str(raw or "").split())
    if not reason:
        raise Refused("A reason is required.")
    return reason[:REASON_MAX]


def _note(value, reason: str) -> str:
    return f"{value} | reason: {reason}"


def _steam_owner(key: str, exclude: int | None = None) -> str | None:
    """Who already answers to this SteamID in the current edition, as words, or None."""
    for p in db.query_all("SELECT id, display_name, steam_id FROM lan_players WHERE edition=%s",
                          (settings.edition,)):
        if p["id"] != exclude and (p["steam_id"] or "").strip() and steam_key(p["steam_id"]) == key:
            return f"{p['display_name']}'s registered SteamID"
    for a in db.query_all(
            "SELECT a.player_id, p.display_name, a.steam_id FROM lan_player_aliases a "
            "JOIN lan_players p ON p.id = a.player_id WHERE a.edition=%s AND a.revoked_at IS NULL",
            (settings.edition,)):
        if steam_key(a["steam_id"]) == key:
            return f"an alternate for {a['display_name']}"
    return None


def _valid_steam(raw) -> str:
    legacy, err = steam_or_error(raw)
    if err:
        raise Refused(err)
    return legacy


def rebind_steam(request, player_id: int, raw, reason) -> None:
    """Replace a player's registered SteamID. Team, paid state and history stay
    on the row, which is the point of re-binding rather than re-registering."""
    reason = clean_reason(reason)
    new = _valid_steam(raw)
    p = _player(player_id)
    if p is None:
        raise Refused("No such player in this edition.")
    key = steam_key(new)
    if (p["steam_id"] or "").strip() and steam_key(p["steam_id"]) == key:
        raise Refused("That is already this player's SteamID.")
    owner = _steam_owner(key, exclude=player_id)
    if owner:
        raise Refused(f"That SteamID is already {owner} in {settings.edition}. "
                      "Revoke or re-bind that one first.")
    _guarded(request, "player_rebind_steam", player_id, "steam_id", p["steam_id"], new,
             _note(p["steam_id"] or "-", reason), _note(new, reason))


def rebind_discord(request, player_id: int, raw, reason) -> None:
    """Point a roster row at a different Discord account. The old account's
    Discord name is cleared rather than left labelling the new one."""
    reason = clean_reason(reason)
    new = parse.snowflake(raw)
    if not new:
        raise Refused("A Discord account id is the long number Discord shows under "
                      "Copy User ID.")
    p = _player(player_id)
    if p is None:
        raise Refused("No such player in this edition.")
    if p["discord_id"] is not None and int(p["discord_id"]) == new:
        raise Refused("That is already this player's Discord account.")
    taken = db.query_one(
        "SELECT display_name FROM lan_players WHERE edition=%s AND discord_id=%s AND id<>%s",
        (settings.edition, new, player_id))
    if taken:
        raise Refused(f"That Discord account is already {taken['display_name']}'s in "
                      f"{settings.edition}. Re-bind that one first.")
    _guarded(request, "player_rebind_discord", player_id, "discord_id", p["discord_id"], new,
             _note(p["discord_id"] or "-", reason), _note(new, reason))


def _guarded(request, action, player_id, column, old, new, old_note, new_note) -> None:
    """The change and its record, both or neither, and only if the row still
    holds what the admin was looking at — a double submit records nothing."""
    same = f"{column} IS NULL" if old is None else f"{column}=%s"
    same_params = () if old is None else (old,)
    sql, params = admin_audit.stmt_request(request, action, f"player:{player_id}",
                                           old_note, new_note)
    head = sql.split(" VALUES ")[0]
    audit = (f"{head} SELECT %s,%s,%s,%s,%s,%s FROM lan_players "
             f"WHERE id=%s AND edition=%s AND {same}",
             (*params, player_id, settings.edition, *same_params))
    extra = ", discord_name=NULL" if column == "discord_id" else ""
    change = (f"UPDATE lan_players SET {column}=%s{extra} WHERE id=%s AND edition=%s AND {same}",
              (new, player_id, settings.edition, *same_params))
    try:
        db.execute_all([audit, change])
    except Exception as e:
        raise Refused("Not saved: the database refused it, most likely because another "
                      "player took that value at the same moment.") from e


def add_alias(request, actor: int, player_id: int, raw, reason) -> None:
    reason = clean_reason(reason)
    new = _valid_steam(raw)
    p = _player(player_id)
    if p is None:
        raise Refused("No such player in this edition.")
    key = steam_key(new)
    if (p["steam_id"] or "").strip() and steam_key(p["steam_id"]) == key:
        raise Refused("That is this player's own registered SteamID, not an alternate.")
    owner = _steam_owner(key)
    if owner:
        raise Refused(f"That SteamID is already {owner} in {settings.edition}.")
    from .auth import SESSION_NAME
    name = request.session.get(SESSION_NAME)
    insert = ("INSERT INTO lan_player_aliases (edition, player_id, steam_id, reason, "
              "created_by, created_by_name) SELECT edition, id, %s, %s, %s, %s FROM lan_players "
              "WHERE id=%s AND edition=%s",
              (new, reason, int(actor), str(name)[:96] if name else None,
               player_id, settings.edition))
    sql, params = admin_audit.stmt_request(request, "player_alias_add", f"player:{player_id}",
                                           None, _note(new, reason))
    audit = (sql.split(" VALUES ")[0] + " SELECT %s,%s,%s,%s,%s,%s FROM lan_players "
             "WHERE id=%s AND edition=%s", (*params, player_id, settings.edition))
    try:
        db.execute_all([insert, audit])
    except Exception as e:
        raise Refused("Not saved: that SteamID became an alternate for someone else "
                      "at the same moment.") from e


def revoke_alias(request, actor: int, alias_id: int, reason) -> int:
    """Stop an alternate resolving. The row stays for the evidence export.
    Returns the player it belonged to."""
    reason = clean_reason(reason)
    a = db.query_one(
        "SELECT id, player_id, steam_id, revoked_at FROM lan_player_aliases "
        "WHERE id=%s AND edition=%s", (alias_id, settings.edition))
    if a is None:
        raise Refused("No such alternate in this edition.")
    if a["revoked_at"]:
        return a["player_id"]
    sql, params = admin_audit.stmt_request(request, "player_alias_revoke",
                                           f"player:{a['player_id']}",
                                           a["steam_id"], _note("revoked", reason))
    head = sql.split(" VALUES ")[0]
    db.execute_all([
        (f"{head} SELECT %s,%s,%s,%s,%s,%s FROM lan_player_aliases "
         "WHERE id=%s AND edition=%s AND revoked_at IS NULL",
         (*params, alias_id, settings.edition)),
        ("UPDATE lan_player_aliases SET revoked_at=NOW(), revoked_by=%s, revoke_reason=%s "
         "WHERE id=%s AND edition=%s AND revoked_at IS NULL",
         (int(actor), reason, alias_id, settings.edition)),
    ])
    return a["player_id"]


EXPORT_COLUMNS = ["edition", "player_id", "player", "team", "primary_steam_id",
                  "primary_steam_id64", "alternate_steam_id", "alternate_steam_id64",
                  "reason", "added_by", "added_by_name", "added_at", "revoked_at",
                  "revoked_by", "revoke_reason"]


def _id64(raw) -> str | None:
    r = normalize_steam_id(raw)
    return r.steam_id64 if r.ok else None


def _when(v) -> str | None:
    return v.isoformat(sep=" ") if hasattr(v, "isoformat") else (str(v) if v else None)


def export_rows(edition: str | None = None) -> list[dict]:
    """Every alternate the edition ever had, for whoever reviews its anticheat
    evidence: a session authenticated as an alternate belongs to this player.
    Revoked rows stay in, with when, so a session can be matched to the window."""
    return [{
        "edition": a["edition"], "player_id": a["player_id"], "player": a["display_name"],
        "team": a["team"], "primary_steam_id": a["primary_steam_id"],
        "primary_steam_id64": _id64(a["primary_steam_id"]),
        "alternate_steam_id": a["steam_id"], "alternate_steam_id64": _id64(a["steam_id"]),
        "reason": a["reason"], "added_by": a["created_by"],
        "added_by_name": a["created_by_name"], "added_at": _when(a["created_at"]),
        "revoked_at": _when(a["revoked_at"]), "revoked_by": a["revoked_by"],
        "revoke_reason": a["revoke_reason"],
    } for a in aliases(edition=edition)]


def _cell(v) -> str:
    """Clan tags lead with formula characters, and a spreadsheet evaluates them."""
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(("=", "+", "-", "@")) else s


def export_csv(edition: str | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(EXPORT_COLUMNS)
    for r in export_rows(edition):
        w.writerow([_cell(r[c]) for c in EXPORT_COLUMNS])
    return buf.getvalue()


def export_json(edition: str | None = None) -> str:
    ed = edition or settings.edition
    return json.dumps({"edition": ed, "aliases": export_rows(ed)}, ensure_ascii=False, indent=2)
