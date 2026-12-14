"""Steam sign-in for registration: the redirect out, the verified callback, and
the staff list of rostered SteamIDs the league has no record of."""
from __future__ import annotations

import logging
import secrets
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from .. import auth, common, db, free_agents, roster_history, steam_openid
from ..config import settings

log = logging.getLogger(__name__)
router = APIRouter()


def _callback_url(request: Request, nonce: str) -> str:
    """The public callback address. Taken from the configured Discord redirect
    where there is one, so both sign-ins agree on what this site is called."""
    known = settings.discord_redirect_uri
    if known.endswith("/auth/callback"):
        base = known[: -len("/auth/callback")] + "/steam/callback"
    else:
        base = str(request.url_for("steam_callback"))
    return f"{base}?n={nonce}"


def _realm(callback: str) -> str:
    scheme, rest = callback.split("://", 1)
    return f"{scheme}://{rest.split('/', 1)[0]}"


def _back(request: Request, dest: str | None, error: bool) -> RedirectResponse:
    dest = common.safe_next(dest) or request.url_for("register_team").path
    if error:
        dest += ("&" if "?" in dest else "?") + "steam_error=1"
    return RedirectResponse(dest, status_code=303)


@router.get("/steam/start", name="steam_start")
def steam_start(request: Request, next: str | None = None):
    me = common.signed_in_id(request)
    if me is None:
        back = common.safe_next(next) or request.url_for("register_team").path
        return RedirectResponse(f"{request.url_for('login')}?next={quote(back, safe='/')}",
                                status_code=303)
    nonce = secrets.token_urlsafe(24)
    # Steam owns the callback's query string, so the return path rides the session.
    request.session[steam_openid.FLOW] = {"n": nonce, "did": me,
                                          "next": common.safe_next(next) or ""}
    callback = _callback_url(request, nonce)
    return RedirectResponse(steam_openid.login_url(callback, _realm(callback)), status_code=303)


@router.get("/steam/callback", name="steam_callback")
async def steam_callback(request: Request):
    # Popped before anything is checked: one flow gets one callback, pass or fail.
    flow = request.session.pop(steam_openid.FLOW, None)
    me = common.signed_in_id(request)
    dest = flow.get("next") if isinstance(flow, dict) else None
    if (not isinstance(flow, dict) or me is None or flow.get("did") != me
            or request.query_params.getlist("n") != [flow.get("n")]):
        log.warning("steam sign-in refused: state")
        return _back(request, dest, error=True)
    result = await run_in_threadpool(
        steam_openid.verify, request.query_params.multi_items(),
        _callback_url(request, flow["n"]))
    if not result.valid:
        log.warning("steam sign-in refused: %s", result.reason)
        return _back(request, dest, error=True)
    steam_openid.remember(request, me, result.steam_id64)
    return _back(request, dest, error=False)


# ── staff: rostered SteamIDs the league does not know ────────────────────
def unknown_to_league() -> dict:
    """Every rostered player in this edition whose SteamID the league has no
    record of, or could not be asked about. A typo and a brand-new player look
    the same here; the list is where staff look, not a verdict."""
    rows = db.query_all(
        "SELECT p.id, p.display_name, p.steam_id, p.steam_verified_at, t.name AS team_name "
        "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id "
        "WHERE p.edition=%s ORDER BY t.name, p.display_name", (settings.edition,))
    history = roster_history.for_roster([r["steam_id"] for r in rows], settings.edition)
    unknown, unchecked, unreadable = [], [], []
    for r in rows:
        id64 = roster_history.id64_of(r["steam_id"])
        if id64 is None:
            unreadable.append(r)
            continue
        h = history["players"][id64]
        r["steam_id64"], r["lan"] = id64, h["lan"]
        if h["league"] is None:
            unchecked.append(r)
        elif not h["league"]["found"]:
            unknown.append(r)
    return {"total": len(rows), "unknown": unknown, "unchecked": unchecked,
            "unreadable": unreadable}


def check_ctx() -> dict:
    """What the "Unknown to the league" tab of Player identity shows. It asks the
    league about every rostered SteamID, so it runs only when that tab is open."""
    return {"check": unknown_to_league(),
            "typed_agents": [a for a in free_agents.admin_list() if not a["steam_verified_at"]],
            "league_configured": bool(settings.league_history_url
                                      and settings.league_history_secret)}


@router.get("/admin/registration/steam-check", name="admin_steam_check")
def admin_steam_check(request: Request):
    """Retired page: the check is the second tab of Player identity."""
    auth.require_admin(request)
    return RedirectResponse(str(request.url_for("admin_identity")) + "?view=check",
                            status_code=302)
