"""Demo / VOD archive. Uploads are zipped server-side (DoD .dem compresses hard)
and require the uploader's alias. Download serves the stored zip."""
import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import auth, common, db, demos, event_field, parse, uploads
from ..config import settings
from ..templating import templates

router = APIRouter()
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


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
    held = common.held_page(request, ctx, "Demo Archive", "Demos")
    if held:
        return held
    rows = demos.listing(team)
    ident = auth.current_identity(request)
    my_matches = (demos.team_matches(ident["team_id"]) + demos.generic_options()) if ident else []
    ctx["demos"] = rows
    ctx["max_mb"] = settings.demo_max_bytes // (1024 * 1024)
    cond, params = event_field.where()
    ctx["teams"] = db.query_all(f"SELECT id, name FROM lan_teams WHERE {cond} ORDER BY name", params)
    ctx["filter_team"] = team
    ctx["my_matches"] = my_matches
    ctx["is_admin"] = auth.is_admin(request)
    return templates.TemplateResponse(request, "demos.html", ctx)


@router.post("/demos/upload", name="demo_upload")
async def demos_upload(
    request: Request,
    file: UploadFile = File(...),
    note: str = Form(""),
    match: str = Form(""),
):
    # Upload requires a roster-linked Discord; the alias is taken from the
    # player's registered roster name (never typed).
    ident = auth.current_identity(request)
    if not ident:
        raise HTTPException(403, "Your Discord must be linked to a roster to upload — ask staff.")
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
        # accept .dem OR an existing zip
        already_zip = (await run_in_threadpool(uploads.starts_with, tmp, b"PK")
                       or orig.lower().endswith(".zip"))

        schedule_id, bracket_mkey, category = _parse_match(match)
        demo_id = db.execute(
            "INSERT INTO lan_demos (alias, team_id, schedule_id, bracket_mkey, category, "
            "original_filename, note, uploaded_by, uploaded_ip) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (alias[:64], ident["team_id"], schedule_id, bracket_mkey, category, orig,
             (note or "").strip()[:255] or None, ident["discord_id"], common.client_ip(request)),
        )
        stored = f"{demo_id:06d}.zip"
        zpath = Path(settings.demo_dir) / stored
        if already_zip:
            await run_in_threadpool(uploads.place, tmp, zpath)  # no double-zip
        else:
            await run_in_threadpool(uploads.zip_into, tmp, zpath, orig)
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
