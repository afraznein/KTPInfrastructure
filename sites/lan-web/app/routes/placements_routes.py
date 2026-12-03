"""Final placements / awards — public podium + standings, admin publishes the
authoritative 1..N order (editor pre-filled with a best-effort suggestion)."""
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import admin_audit, auth, common, db, event_field, parse, placements, seeding
from ..templating import templates

router = APIRouter()


@router.get("/placements", name="placements")
def placements_page(request: Request):
    ctx = common.base_ctx(request, "placements")
    held = common.held_page(request, ctx, "Final Placements", "Final placements")
    if held:
        return held
    placed = placements.get_placements()
    champ = placements.bracket_champion()
    is_admin = auth.is_admin(request)

    cond, params = event_field.where()
    all_teams = db.query_all(f"SELECT id, name, tag FROM lan_teams WHERE {cond} ORDER BY name", params)
    slots = []
    if is_admin:
        # current published order, else the suggestion, as one selected id per place
        sel = [p["id"] for p in placed] or placements.suggested_placements()
        slots = [(i + 1, sel[i] if i < len(sel) else None) for i in range(len(all_teams))]

    ctx.update(
        placements=placed,
        champion=champ,
        is_admin=is_admin,
        all_teams=all_teams,
        slots=slots,
        published=bool(placed),
        preview=seeding.get_setting("preview_banner") == "1",
    )
    return templates.TemplateResponse(request, "placements.html", ctx)


@router.post("/admin/placements/set", name="placements_set")
async def placements_set(request: Request):
    auth.require_admin(request)
    f = await request.form()
    if f.get("clear"):
        admin_audit.setting_change(request, "placements_clear", "final_placements", "[]")
        return RedirectResponse(request.url_for("placements"), status_code=303)
    cond, params = event_field.where()
    n = db.query_one(f"SELECT COUNT(*) AS n FROM lan_teams WHERE {cond}", params)["n"]
    order, seen = [], set()
    for i in range(1, n + 1):
        tid = parse.as_int(f.get(f"place_{i}"))
        if tid is None:
            continue  # allow partial publish (e.g. only top placements decided)
        if tid in seen:
            raise HTTPException(400, "Each team can be placed only once.")
        seen.add(tid)
        order.append(tid)
    admin_audit.setting_change(request, "placements_set", "final_placements", json.dumps(order))
    return RedirectResponse(request.url_for("placements"), status_code=303)
