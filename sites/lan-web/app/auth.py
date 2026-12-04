"""Discord OAuth + session identity.

Two distinct states, kept separate on purpose:
  - session_user(): authenticated via Discord (we know their snowflake)
  - current_identity(): that Discord account is linked to a LAN roster row
  - approved_identity(): and staff have approved that row's team
A user can be the first without the second (logged in, but not yet drafted),
and the second without the third (registered a team nobody has reviewed)."""
from __future__ import annotations

from typing import Optional

from authlib.integrations.starlette_client import OAuth
from fastapi import HTTPException, Request

from . import db, parse
from .config import settings

oauth = OAuth()
oauth.register(
    name="discord",
    client_id=settings.discord_client_id,
    client_secret=settings.discord_client_secret,
    access_token_url="https://discord.com/api/oauth2/token",
    authorize_url="https://discord.com/api/oauth2/authorize",
    api_base_url="https://discord.com/api/",
    client_kwargs={
        "scope": "identify",
        "token_endpoint_auth_method": "client_secret_post",
    },
)

SESSION_ID = "discord_id"
SESSION_NAME = "discord_name"


def session_user(request: Request) -> Optional[dict]:
    """Whoever is signed in via Discord, regardless of roster linkage."""
    did = request.session.get(SESSION_ID)
    if not did:
        return None
    return {"discord_id": did, "discord_name": request.session.get(SESSION_NAME)}


def current_identity(request: Request) -> Optional[dict]:
    """The LAN roster record tied to the signed-in Discord account, or None."""
    did = request.session.get(SESSION_ID)
    if not did:
        return None
    return db.query_one(
        """
        SELECT p.id AS player_id, p.discord_id, p.discord_name, p.display_name,
               p.steam_id, p.is_captain, p.team_id,
               t.name AS team_name, t.tag AS team_tag, t.seed,
               t.registered_by, t.approved_at
        FROM lan_players p
        JOIN lan_teams t ON t.id = p.team_id
        WHERE p.discord_id = %s AND p.edition = %s
        """,
        (did, settings.edition),
    )


def team_is_approved(row: Optional[dict]) -> bool:
    """Whether a roster row's team is in the public field: staff-added, or a
    registration staff approved. The same rule as registration.PUBLIC_TEAMS."""
    return bool(row) and (row.get("registered_by") is None or row.get("approved_at") is not None)


def approved_identity(request: Request) -> Optional[dict]:
    """current_identity once the team is approved. Self-registration creates a
    roster row with no review, so the row alone must not unlock anything public.
    Staff keep whatever their own roster row gave them."""
    ident = current_identity(request)
    if ident and (team_is_approved(ident) or is_admin(request)):
        return ident
    return None


def require_login(request: Request) -> dict:
    ident = current_identity(request)
    if not ident:
        raise HTTPException(status_code=401, detail="Linked Discord login required")
    return ident


def require_captain(request: Request) -> dict:
    ident = require_login(request)
    if not ident["is_captain"]:
        raise HTTPException(status_code=403, detail="Team captain only")
    return ident


def list_db_admins() -> list[dict]:
    """Web-granted admins (lan_admins). Empty if the table isn't there yet
    (pre-migration), so admin checks degrade to env-only rather than 500."""
    try:
        return db.query_all(
            "SELECT discord_id, label, added_by, added_at FROM lan_admins ORDER BY added_at"
        )
    except Exception:
        return []


def db_admin_ids() -> set:
    return {int(r["discord_id"]) for r in list_db_admins()}


def is_admin(request: Request) -> bool:
    """Admin if the signed-in Discord id is a config bootstrap admin (env) or
    has been granted access from the staff page (lan_admins)."""
    did = request.session.get(SESSION_ID)
    if did is None:
        return False
    if int(did) in settings.admin_discord_ids:
        return True
    return int(did) in db_admin_ids()


def is_master_admin(request: Request) -> bool:
    """Staff who also decide: they hold the award checkbox and see the tally.

    Conjoined with is_admin rather than checked alone — a master is staff plus,
    never staff instead, so revoking someone's staff access revokes this too."""
    if not is_admin(request):
        return False
    return int(request.session.get(SESSION_ID)) in settings.master_admin_discord_ids


def require_master_admin(request: Request) -> int:
    if not is_master_admin(request):
        raise HTTPException(status_code=403, detail="Master admins only")
    return request.session.get(SESSION_ID)


def is_owner(request: Request) -> bool:
    """The single account allowed to end a vote. Not the admin list — closing a
    category is final for everyone, so it must not widen as staff are added."""
    did = request.session.get(SESSION_ID)
    owner = parse.snowflake(settings.owner_discord_id)
    return bool(did) and owner is not None and int(did) == owner


def require_owner(request: Request) -> int:
    if not is_owner(request):
        raise HTTPException(status_code=403, detail="Only the event owner can do that.")
    return request.session.get(SESSION_ID)


def require_admin(request: Request) -> int:
    if not is_admin(request):
        raise HTTPException(status_code=403, detail="LAN staff only")
    return request.session.get(SESSION_ID)
