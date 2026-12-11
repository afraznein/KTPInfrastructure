"""Free agents for the current edition: players without a team who list
themselves so a captain can find them and staff can place them.

Routes live in routes/free_agent_routes.py. The list is public by operator
ruling. A SteamID is stored for staff and shown publicly only when the player
ticks to include it, and the public read never selects it otherwise. The Discord
handle is selected only for staff and this edition's captains."""
from __future__ import annotations

from . import db
from .config import settings

ROLES = ("Rifle", "Assault (SMG / STG)", "Sniper", "Machine gun", "Flexible")

ALIAS_MAX, SHORT_MAX, NOTES_MAX = 64, 200, 1000

# Someone who joins a team by invite after listing drops off the list without
# their row having to be deleted by the invite path.
_UNPLACED = ("f.edition=%s AND NOT EXISTS (SELECT 1 FROM lan_players p "
             "WHERE p.edition=f.edition AND p.discord_id=f.discord_id)")


def clean_notes(raw) -> str:
    """Keeps line breaks, drops blank runs and trailing space, caps the length."""
    lines = [" ".join(ln.split()) for ln in (raw or "").replace("\r", "\n").split("\n")]
    out, blank = [], False
    for ln in lines:
        if not ln:
            if out and not blank:
                out.append("")
            blank = True
            continue
        out.append(ln)
        blank = False
    return "\n".join(out).strip()[:NOTES_MAX]


def refresh_name(discord_id, name) -> None:
    """Keep the Discord name captains see current: it is copied at listing time
    and a player can rename on Discord at any point after. Never raises."""
    name = " ".join(str(name or "").split())[:64]
    if not name:
        return
    try:
        db.execute("UPDATE lan_free_agents SET discord_name=%s WHERE discord_id=%s AND edition=%s "
                   "AND (discord_name IS NULL OR discord_name<>%s)",
                   (name, int(discord_id), settings.edition, name))
    except Exception:
        pass


def mine(discord_id) -> dict | None:
    return db.query_one(
        "SELECT id, display_name, steam_id, steam_verified_at, show_steam, role, experience, "
        "availability, notes, created_at, updated_at FROM lan_free_agents "
        "WHERE discord_id=%s AND edition=%s",
        (int(discord_id), settings.edition))


def public_list(with_contact: bool = False) -> list[dict]:
    contact = "f.discord_name, " if with_contact else ""
    return db.query_all(
        f"SELECT f.id, f.display_name, {contact}f.role, f.experience, f.availability, f.notes, "
        "CASE WHEN f.show_steam=1 THEN f.steam_id ELSE NULL END AS steam_id "
        f"FROM lan_free_agents f WHERE {_UNPLACED} ORDER BY f.created_at, f.id",
        (settings.edition,))


def admin_list() -> list[dict]:
    return db.query_all(
        "SELECT f.id, f.discord_id, f.discord_name, f.display_name, f.steam_id, "
        "f.steam_verified_at, f.show_steam, f.role, f.experience, f.availability, f.notes, "
        "f.created_at "
        f"FROM lan_free_agents f WHERE {_UNPLACED} ORDER BY f.created_at, f.id",
        (settings.edition,))


def by_id(agent_id) -> dict | None:
    return db.query_one(
        "SELECT id, discord_id, display_name, steam_id FROM lan_free_agents "
        "WHERE id=%s AND edition=%s", (agent_id, settings.edition))


def listed(agent_id) -> dict | None:
    """A listing still on the public list: in this edition and on no roster."""
    return db.query_one(
        "SELECT f.id, f.display_name, f.steam_id, f.show_steam FROM lan_free_agents f "
        f"WHERE f.id=%s AND {_UNPLACED}", (agent_id, settings.edition))
