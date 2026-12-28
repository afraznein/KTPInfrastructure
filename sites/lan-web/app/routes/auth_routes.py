"""Discord OAuth login/callback/logout + the signed-in dossier."""
import httpx
from authlib.integrations.base_client.errors import OAuthError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import admin_audit, auth, common, db
from .. import free_agents
from .. import registration, steam_openid
from . import checkin_routes
from ..config import settings
from ..templating import templates

router = APIRouter()

SESSION_NEXT = "post_login_next"


@router.get("/login", name="login")
async def login(request: Request, next: str | None = None):
    if not settings.discord_client_id:
        raise HTTPException(503, "Discord OAuth not configured (set DISCORD_CLIENT_ID/SECRET).")
    # Discord owns the callback's query string, so the return path rides the session.
    request.session[SESSION_NEXT] = common.safe_next(next) or ""
    redirect_uri = settings.discord_redirect_uri or str(request.url_for("auth_callback"))
    return await auth.oauth.discord.authorize_redirect(request, redirect_uri)


@router.get("/auth/callback", name="auth_callback")
async def auth_callback(request: Request):
    failed = str(request.url_for("me_page")) + "?signin=failed"
    try:
        token = await auth.oauth.discord.authorize_access_token(request)
        resp = await auth.oauth.discord.get("users/@me", token=token)
        profile = resp.json()
        discord_id = int(profile["id"])
    except (OAuthError, httpx.HTTPError, ValueError, KeyError, TypeError):
        # Cancelled at Discord, a stale state cookie, Discord unreachable or an
        # error body. /login would bounce straight back, so land on a page that says so.
        return RedirectResponse(failed, status_code=303)
    request.session[auth.SESSION_ID] = discord_id
    request.session[auth.SESSION_NAME] = profile.get("global_name") or profile.get("username")
    free_agents.refresh_name(discord_id, request.session[auth.SESSION_NAME])
    dest = common.safe_next(request.session.pop(SESSION_NEXT, "")) or str(request.url_for("me_page"))
    return RedirectResponse(url=dest)


# POST, so another site cannot sign a visitor out with a link or an image.
@router.post("/logout", name="logout")
async def logout(request: Request, next: str | None = None):
    dest = common.safe_next(next) or common.home_url(request)
    request.session.clear()
    return RedirectResponse(url=dest, status_code=303)


ALIAS_MAX = 64
ROSTERS_LOCKED = "Rosters are locked, so your alias can no longer be changed here. Ask staff."


def _me_page(request: Request, status_code: int = 200, **extra):
    ctx = common.base_ctx(request, "")
    ctx["reg"] = registration.status()
    lock = registration.rosters_lock_at()
    ctx.update(alias_locked=registration.rosters_locked(), alias_max=ALIAS_MAX, alias_error="",
               alias_saved=bool(request.query_params.get("alias")),
               steam_saved=bool(request.query_params.get("steam")), steam_error="",
               steam_failed=bool(request.query_params.get("steam_error")),
               signin_failed=request.query_params.get("signin") == "failed",
               alias_until=lock.astimezone(common.event_tz()).strftime("%d %b %Y, %H:%M %Z")
               if lock else "")
    ctx["status"] = _extra(lambda: _status(ctx["ident"])) if ctx["ident"] else None
    me = common.signed_in_id(request)
    ctx["steam_proof"] = steam_openid.proven(request, me) if ctx["ident"] else None
    ctx["fa_listing"] = _extra(lambda: free_agents.mine(me)) if me is not None and not ctx["ident"] else None
    ctx.update(extra)
    return templates.TemplateResponse(request, "me.html", ctx, status_code=status_code)


def _extra(read):
    """The status panel is a convenience; a failed read of it must not take the profile page down."""
    try:
        return read()
    except Exception:
        return None


def _status(ident: dict) -> dict:
    """Where the signed-in player stands: their own row only, never a teammate's."""
    row = db.query_one(
        "SELECT is_sub, steam_verified_at, paid_at, checked_in_at, accepted_rules_at "
        "FROM lan_players WHERE id=%s AND edition=%s",
        (ident["player_id"], settings.edition)) or {}
    if not ident.get("registered_by"):
        team_state = "staff"
    elif ident.get("approved_at"):
        team_state = "approved"
    else:
        team_state = "refused" if registration.refusals([ident["team_id"]]) else "pending"
    try:
        checkin_open = checkin_routes.is_open()
    except Exception:
        checkin_open = False
    return {
        "team_state": team_state,
        "is_sub": bool(row.get("is_sub")),
        "steam_proven": bool(row.get("steam_verified_at")),
        "paid": bool(row.get("paid_at")),
        "payment_info": settings.payment_info,
        "checked_in": checkin_routes.receipt_time(row["checked_in_at"])
        if row.get("checked_in_at") else "",
        "checkin_open": checkin_open,
        "rules_owed": bool(row) and not row.get("accepted_rules_at"),
    }


@router.get("/me", name="me_page")
def me(request: Request):
    return _me_page(request, next_match=_next_match(request))


def _next_match(request: Request):
    from .. import event_field, next_match
    try:
        drawn = event_field.schedule_drawn()
    except Exception:
        drawn = False
    return next_match.for_ident(auth.current_identity(request), auth.is_admin(request), drawn)


@router.post("/me/alias", name="me_alias")
async def me_alias(request: Request):
    """A rostered player renames themselves, until rosters lock. Nothing else
    about the roster row can be changed here."""
    ident = auth.require_login(request)
    f = await request.form()
    if "steam_id" in f or "discord_id" in f:
        raise HTTPException(400, "Only your alias can be changed here. Staff change a SteamID.")
    if registration.rosters_locked():
        return _me_page(request, 403, alias_error=ROSTERS_LOCKED)
    alias = common.clean_text(f.get("display_name"), ALIAS_MAX)
    if not alias:
        return _me_page(request, 400, alias_error="Your player alias is required.")
    if alias != ident["display_name"]:
        db.execute_all([
            ("UPDATE lan_players SET display_name=%s WHERE id=%s AND edition=%s",
             (alias, ident["player_id"], settings.edition)),
            admin_audit.stmt_request(request, "player_alias_self", f"player:{ident['player_id']}",
                                     ident["display_name"], alias),
        ])
    return RedirectResponse(str(request.url_for("me_page")) + "?alias=1", status_code=303)


STEAM_LOCKED = "Rosters are locked, so your SteamID can no longer be changed here. Ask staff."
STEAM_NOT_PROVEN = "Sign in through Steam first, then save. A Steam sign-in is good for a short while."
STEAM_HELD = ("That SteamID is already on a roster or lent as an alternate in this event, "
              "so it was not saved. Ask staff.")


@router.post("/me/steam", name="me_steam")
async def me_steam(request: Request):
    """A rostered player replaces their SteamID with the one a Steam sign-in just
    proved, until rosters lock. Team, paid mark and check-in stay on the row."""
    ident = auth.require_login(request)
    if registration.rosters_locked():
        return _me_page(request, 403, steam_error=STEAM_LOCKED)
    proven = steam_openid.proven(request, ident["discord_id"])
    if proven is None:
        return _me_page(request, 400, steam_error=STEAM_NOT_PROVEN)
    new, old = proven.legacy, ident["steam_id"]
    if registration.steam_owner(registration.steam_key(new), exclude=ident["player_id"]):
        return _me_page(request, 409, steam_error=STEAM_HELD)
    row = db.query_one("SELECT steam_verified_at FROM lan_players WHERE id=%s AND edition=%s",
                       (ident["player_id"], settings.edition)) or {}
    same = "steam_id=%s" if old else "steam_id IS NULL"
    same_params = (old,) if old else ()
    was = f"{old or '-'}" + ("" if row.get("steam_verified_at") else " (not proven)")
    try:
        db.execute_all([
            ("UPDATE lan_players SET steam_id=%s, steam_verified_at=NOW() "
             f"WHERE id=%s AND edition=%s AND {same}",
             (new, ident["player_id"], settings.edition, *same_params)),
            # Written only if the row now holds the proven id, so a stale form records nothing.
            admin_audit.guarded_stmt_request(
                request, "player_steam_self", f"player:{ident['player_id']}", was,
                f"{new} (Steam sign-in)", table="lan_players",
                where="id=%s AND edition=%s AND steam_id=%s",
                where_params=(ident["player_id"], settings.edition, new)),
        ])
    except db.IntegrityError:
        return _me_page(request, 409, steam_error=STEAM_HELD)
    steam_openid.forget(request)
    return RedirectResponse(str(request.url_for("me_page")) + "?steam=1", status_code=303)
