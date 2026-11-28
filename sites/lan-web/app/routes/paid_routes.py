"""Staff toggle for the entry-fee paid flag, one player per click, from the
registration staff view."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import auth, paid, parse

router = APIRouter()


@router.post("/admin/registration/paid", name="admin_player_paid")
async def admin_player_paid(request: Request):
    me = auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    row = paid.player(pid) if pid is not None else None
    if row is None:
        raise HTTPException(400, "No such player in this edition.")
    if not row["confirmed"]:
        raise HTTPException(400, "Only confirmed players can be marked paid.")
    want = bool(f.get("paid"))
    if want != bool(row["paid_at"]):
        paid.set_paid(request, int(me), pid, want)
    return RedirectResponse(str(request.url_for("admin_registration")) + f"#player-{pid}",
                            status_code=303)
