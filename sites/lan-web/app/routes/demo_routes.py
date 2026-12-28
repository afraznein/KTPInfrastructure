"""Demo / VOD archive. Uploads are zipped server-side (DoD .dem compresses hard)
and require the uploader's alias. Download serves the stored zip."""
import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import admin_audit, auth, common, db, demos, event_field, parse, uploads
from ..config import settings
from ..templating import templates

router = APIRouter()
STAFF_ALIAS = "Staff"
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
# Per uploader in the running edition; staff are exempt, as they are for photos.
DEMOS_PER_HOUR = 6
DEMOS_PER_ACCOUNT = 30


def _parse_match(raw: str):
    """'sat:123' / 'bkt:QF1' / 'gen:draft' -> (schedule_id, bracket_mkey, category).

    A gen: value is whitelisted here rather than trusted from the form — it is
    written straight into an ENUM column, and an out-of-range value would be a
    STRICT_TRANS_TABLES error on insert."""
    raw = (raw or "").strip()
    sched_id = parse.as_int(raw[4:]) if raw.startswith("sat:") else None
    if sched_id is not None:
        return sched_id, None, "match"
    if raw.startswith("bkt:") and raw[4:]:
        return None, raw[4:][:8], "match"
    if raw.startswith("gen:") and raw[4:] in demos.GENERIC:
        return None, None, raw[4:]
    return None, None, "match"


@router.get("/demos", name="demos")
def demos_page(request: Request, team: int | None = None):
    ctx = common.base_ctx(request, "demos")
    held = common.held_page(request, ctx, "Demos", "Demos")
    if held:
        return held
    rows = demos.listing(team)
    ident = auth.approved_identity(request)
    my_matches = (demos.team_matches(ident["team_id"]) + demos.generic_options()) if ident else []
    as_staff = ident is None and auth.is_admin(request)
    if as_staff:
        my_matches = demos.all_matches() + demos.generic_options()
    ctx["as_staff"] = as_staff
    ctx["may_upload"] = ident is not None or as_staff
    ctx["awaiting_approval"] = ident is None and ctx["ident"] is not None
    ctx["demos"] = rows
    ctx["max_mb"] = settings.demo_max_bytes // (1024 * 1024)
    cond, params = event_field.where()
    ctx["teams"] = db.query_all(f"SELECT id, name FROM lan_teams WHERE {cond} ORDER BY name", params)
    ctx["filter_team"] = team
    ctx["my_matches"] = my_matches
    ctx["is_admin"] = auth.is_admin(request)
    return templates.TemplateResponse(request, "demos.html", ctx)


def _check_demo_limits(discord_id) -> None:
    r = db.query_one(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(d.uploaded_at > NOW() - INTERVAL 1 HOUR), 0) AS last_hour "
        "FROM lan_demos d JOIN lan_teams t ON t.id = d.team_id "
        "WHERE d.uploaded_by=%s AND d.edition=%s", (discord_id, settings.edition)) or {}
    if int(r.get("last_hour") or 0) >= DEMOS_PER_HOUR:
        raise HTTPException(429, f"That is {DEMOS_PER_HOUR} demos this hour; try again later.")
    if int(r.get("total") or 0) >= DEMOS_PER_ACCOUNT:
        raise HTTPException(429, f"You have uploaded {DEMOS_PER_ACCOUNT} demos, the most one "
                                 "account can. Ask staff if you have more.")


@router.post("/demos/upload", name="demo_upload")
async def demos_upload(
    request: Request,
    file: UploadFile = File(...),
    note: str = Form(""),
    match: str = Form(""),
    edition_key: str = Form("", alias="edition"),
):
    common.require_running_edition(edition_key)
    # The alias is the player's registered roster name, never typed.
    ident = auth.approved_identity(request)
    staff = auth.is_admin(request)
    if not ident and staff:
        # Filed under no player and no team, so the match is what says whose demo it is.
        if match not in {m["value"] for m in demos.all_matches() + demos.generic_options()}:
            raise HTTPException(400, "Pick the match this demo is from.")
        ident = {"display_name": STAFF_ALIAS, "team_id": None,
                 "discord_id": auth.session_user(request)["discord_id"]}
    if not ident:
        if auth.current_identity(request):
            raise HTTPException(403, "Demo uploads open once staff approve your team.")
        raise HTTPException(403, "Your Discord must be linked to a roster to upload — ask staff.")
    if not staff:
        _check_demo_limits(ident["discord_id"])
    alias = ident["display_name"]
    limit_mb = settings.demo_max_bytes // (1024 * 1024)
    try:
        tmp, size = await run_in_threadpool(
            uploads.spool, file.file, settings.demo_dir, settings.demo_max_bytes)
    except uploads.TooLarge:
        raise HTTPException(413, f"File exceeds the {limit_mb} MB limit.")
    try:
        if not size:
            raise HTTPException(400, "Empty file.")
        orig = (_SAFE.sub("_", file.filename or "demo.dem") or "demo.dem")[:255]
        kind = await run_in_threadpool(uploads.demo_kind, tmp)
        if kind is None:
            raise HTTPException(400, "That file is not a GoldSrc demo (.dem), or a zip holding only demos.")
        already_zip = kind == "zip"

        schedule_id, bracket_mkey, category = _parse_match(match)
        demo_id = db.execute(
            "INSERT INTO lan_demos (edition, alias, team_id, schedule_id, bracket_mkey, category, "
            "original_filename, note, uploaded_by, uploaded_ip) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (settings.edition, alias[:64], ident["team_id"], schedule_id, bracket_mkey, category, orig,
             (note or "").strip()[:255] or None, ident["discord_id"], common.client_ip(request)),
        )
        stored = f"{demo_id:06d}.zip"
        zpath = Path(settings.demo_dir) / stored
        try:
            if already_zip:
                await run_in_threadpool(uploads.place, tmp, zpath)  # no double-zip
            else:
                await run_in_threadpool(uploads.zip_into, tmp, zpath, orig)
        except BaseException:
            db.execute("DELETE FROM lan_demos WHERE id=%s", (demo_id,))
            raise
    finally:
        await run_in_threadpool(uploads.discard, tmp)
    db.execute(
        "UPDATE lan_demos SET stored_name=%s, size_bytes=%s WHERE id=%s",
        (stored, zpath.stat().st_size, demo_id),
    )
    if common.wants_json(request):
        return JSONResponse({"ok": True, "id": demo_id})
    return RedirectResponse(request.url_for("demos"), status_code=303)


@router.get("/demos/{demo_id}/download")
def demos_download(demo_id: int):
    row = db.query_one(
        "SELECT alias, original_filename, stored_name FROM lan_demos WHERE id=%s", (demo_id,)
    )
    if not row or not row["stored_name"]:
        raise HTTPException(404, "Not found.")
    path = Path(settings.demo_dir) / row["stored_name"]
    if not path.is_file():
        raise HTTPException(404, "Stored file missing.")
    dl = _SAFE.sub("_", f"{row['alias']}_{row['original_filename']}")
    if not dl.lower().endswith(".zip"):
        dl += ".zip"
    return FileResponse(str(path), media_type="application/zip", filename=dl)


@router.post("/admin/demos/delete", name="demo_delete")
async def demo_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    did = parse.as_int(f.get("demo_id"))
    if did is None:
        raise HTTPException(400, "A demo id is required.")
    row = db.query_one(
        "SELECT stored_name, original_filename, alias, uploaded_by FROM lan_demos WHERE id=%s", (did,))
    back = RedirectResponse(request.url_for("demos"), status_code=303)
    if row is None:  # already gone; the file unlink and the DELETE both no-op
        return back
    if row["stored_name"]:
        p = Path(settings.demo_dir) / row["stored_name"]
        if p.is_file():
            p.unlink()
    # The file is gone from disk by now, so the record carries what it was and who posted it.
    db.execute_all([
        ("DELETE FROM lan_demos WHERE id=%s", (did,)),
        admin_audit.stmt_request(
            request, "demo_delete", f"demo:{did}",
            f"{row['original_filename'] or '?'} / {row['alias'] or '-'} / "
            f"uploaded by {row['uploaded_by'] or '-'}", None),
    ])
    return back
