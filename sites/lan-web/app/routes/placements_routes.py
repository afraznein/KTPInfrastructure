"""Final placements / awards — public podium + standings, admin publishes the
authoritative 1..N order (editor pre-filled with a best-effort suggestion)."""
import json

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from .. import admin_audit, auth, common, db, event_field, parse, placements, seeding
from ..templating import templates

router = APIRouter()


PLACEMENTS_RESULT = "placements_result"


@router.get("/placements", name="placements")
def placements_page(request: Request):
    return _placements_view(request)


def _places(n: int) -> str:
    return f"{n} place" + ("" if n == 1 else "s")


def _placements_view(request: Request, typed: list | None = None, error: str = "",
                     ask: dict | None = None, code: int = 200):
    """The Placements page; `typed` is a sent form's order, blanks as None."""
    ctx = common.base_ctx(request, "placements")
    held = common.held_page(request, ctx, "Placements", "Final placements")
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
        sel = typed or [p["id"] for p in placed] or placements.suggested_placements()
        slots = [(i + 1, sel[i] if i < len(sel) else None) for i in range(len(all_teams))]

    ctx.update(
        placements=placed,
        champion=champ,
        is_admin=is_admin,
        all_teams=all_teams,
        slots=slots,
        published=bool(placed),
        error=error,
        ask=ask,
        result=request.session.pop(PLACEMENTS_RESULT, None) if is_admin else None,
        preview=seeding.get_setting("preview_banner") == "1",
    )
    return templates.TemplateResponse(request, "placements.html", ctx, status_code=code)


@router.post("/admin/placements/set", name="placements_set")
async def placements_set(request: Request):
    auth.require_admin(request)
    f = await request.form()
    if f.get("clear"):
        admin_audit.setting_change(request, "placements_clear", "final_placements", "[]")
        request.session[PLACEMENTS_RESULT] = {"ok": True, "text": "Placements cleared. Nothing is published."}
        return RedirectResponse(request.url_for("placements"), status_code=303)
    cond, params = event_field.where()
    n = db.query_one(f"SELECT COUNT(*) AS n FROM lan_teams WHERE {cond}", params)["n"]
    typed = [parse.as_int(f.get(f"place_{i}")) for i in range(1, n + 1)]
    order = [t for t in typed if t is not None]
    twice = {t for t in order if order.count(t) > 1}
    if twice:
        names = {r["id"]: r["name"] for r in db.query_all(
            f"SELECT id, name FROM lan_teams WHERE {cond}", params)}
        return _placements_view(request, typed, (
            f"{common.listed(sorted(names.get(t, 'A team') for t in twice))} was chosen more than once. "
            "Each team can be placed only once. Nothing was published."), code=400)
    if len(order) < n and not f.get("confirmed"):
        left = n - len(order)
        # The published list has no gaps, so a blank in the middle moves the rest up.
        gap = any(t is None for t in typed[:len(order)])
        text = (f"Publish {len(order)} of {_places(n)}? {left} team{' ' if left == 1 else 's '}"
                f"will not be listed.")
        if gap and order:
            text += " Teams below a blank place move up to fill it."
        return _placements_view(request, typed, ask=common.ask(
            text, f"Publish {_places(len(order))}", request.url_for("placements_set"),
            request.url_for("placements"), dict(f)), code=409)
    admin_audit.setting_change(request, "placements_set", "final_placements", json.dumps(order))
    request.session[PLACEMENTS_RESULT] = {"ok": True, "text": f"Published {_places(len(order))}."}
    return RedirectResponse(request.url_for("placements"), status_code=303)
