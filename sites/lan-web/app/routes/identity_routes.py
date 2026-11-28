"""Staff identity fixes at the event: re-bind a player's Discord account or
SteamID, add or revoke an alternate SteamID, and export the alternates for
anticheat review. Every route is staff-only."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from .. import admin_audit, auth, common, identity, parse
from ..config import settings
from ..templating import templates

router = APIRouter()


def _page(request, player_id: int, error: str | None = None, status: int = 200):
    p = identity.player(player_id)
    if p is None:
        raise HTTPException(404, "No such player in this edition.")
    ctx = common.base_ctx(request, "admin")
    ctx.update(p=p, edition=settings.edition, error=error,
               history=[r for r in admin_audit.recent(limit=200, target=f"player:{player_id}")
                        if r["target"] == f"player:{player_id}"])
    return templates.TemplateResponse(request, "admin_identity_player.html", ctx,
                                      status_code=status)


def _back(request, player_id: int):
    return RedirectResponse(
        str(request.url_for("admin_identity_player", player_id=player_id)), status_code=303)


@router.get("/admin/identity", name="admin_identity")
def admin_identity(request: Request):
    auth.require_admin(request)
    ctx = common.base_ctx(request, "admin")
    ctx.update(edition=settings.edition, players=identity.players(),
               aliases=identity.aliases())
    return templates.TemplateResponse(request, "admin_identity.html", ctx)


@router.get("/admin/identity/player/{player_id}", name="admin_identity_player")
def admin_identity_player(request: Request, player_id: int):
    auth.require_admin(request)
    return _page(request, player_id)


async def _form(request):
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    if pid is None or identity.player(pid) is None:
        raise HTTPException(404, "No such player in this edition.")
    return f, pid


@router.post("/admin/identity/rebind", name="admin_identity_rebind")
async def admin_identity_rebind(request: Request):
    auth.require_admin(request)
    f, pid = await _form(request)
    field = f.get("field")
    try:
        if field == "steam":
            identity.rebind_steam(request, pid, f.get("value"), f.get("reason"))
        elif field == "discord":
            identity.rebind_discord(request, pid, f.get("value"), f.get("reason"))
        else:
            raise HTTPException(400, "Re-bind either the SteamID or the Discord account.")
    except identity.Refused as e:
        return _page(request, pid, str(e), 409)
    return _back(request, pid)


@router.post("/admin/identity/alias/add", name="admin_identity_alias_add")
async def admin_identity_alias_add(request: Request):
    me = auth.require_admin(request)
    f, pid = await _form(request)
    try:
        identity.add_alias(request, int(me), pid, f.get("steam_id"), f.get("reason"))
    except identity.Refused as e:
        return _page(request, pid, str(e), 409)
    return _back(request, pid)


@router.post("/admin/identity/alias/revoke", name="admin_identity_alias_revoke")
async def admin_identity_alias_revoke(request: Request):
    me = auth.require_admin(request)
    f = await request.form()
    aid = parse.as_int(f.get("alias_id"))
    pid = parse.as_int(f.get("player_id"))
    if aid is None:
        raise HTTPException(404, "No such alternate in this edition.")
    try:
        pid = identity.revoke_alias(request, int(me), aid, f.get("reason"))
    except identity.Refused as e:
        if pid is None or identity.player(pid) is None:
            raise HTTPException(404, str(e))
        return _page(request, pid, str(e), 409)
    return _back(request, pid)


def _download(body: str, media: str, ext: str) -> Response:
    name = f"lan-alternate-steamids-{settings.edition}.{ext}"
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store"})


@router.get("/admin/identity/aliases.csv", name="admin_identity_export_csv")
def admin_identity_export_csv(request: Request):
    auth.require_admin(request)
    return _download(identity.export_csv(), "text/csv; charset=utf-8", "csv")


@router.get("/admin/identity/aliases.json", name="admin_identity_export_json")
def admin_identity_export_json(request: Request):
    auth.require_admin(request)
    return _download(identity.export_json(), "application/json", "json")
