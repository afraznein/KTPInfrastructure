"""Discord OAuth login/callback/logout + the signed-in dossier."""
from authlib.integrations.base_client.errors import OAuthError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import auth, common
from .. import registration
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
    try:
        token = await auth.oauth.discord.authorize_access_token(request)
    except OAuthError:
        # Cancelled at Discord, or a stale state cookie: offer the sign-in again.
        return RedirectResponse(request.url_for("login"), status_code=303)
    resp = await auth.oauth.discord.get("users/@me", token=token)
    profile = resp.json()
    request.session[auth.SESSION_ID] = int(profile["id"])
    request.session[auth.SESSION_NAME] = profile.get("global_name") or profile.get("username")
    dest = common.safe_next(request.session.pop(SESSION_NEXT, "")) or str(request.url_for("me_page"))
    return RedirectResponse(url=dest)


# POST, so another site cannot sign a visitor out with a link or an image.
@router.post("/logout", name="logout")
async def logout(request: Request, next: str | None = None):
    dest = common.safe_next(next) or common.home_url(request)
    request.session.clear()
    return RedirectResponse(url=dest, status_code=303)


@router.get("/me", name="me_page")
def me(request: Request):
    ctx = common.base_ctx(request, "")
    ctx["reg"] = registration.status()
    return templates.TemplateResponse(request, "me.html", ctx)
