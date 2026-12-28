"""Post-event extras: awards voting and the photo gallery.

Both are the running edition's. A photo's file is served, and taken down, by
its id whatever its edition: the archive links to its photos, and a takedown
request does not stop applying when the next event opens."""
import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import admin_audit, auth, awards, common, db, parse, photos, uploads
from ..config import edition, settings
from ..templating import templates

router = APIRouter()
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_IMG_EXT = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
            "webp": "image/webp", "gif": "image/gif"}
# Per uploader in the running edition; staff are exempt because they post the event's own photo dumps.
PHOTOS_PER_HOUR = 10
PHOTOS_PER_ACCOUNT = 60


# ── awards ───────────────────────────────────────────────────────────────
@router.get("/awards", name="awards")
def awards_page(request: Request):
    return _awards_view(request)


def _awards_view(request: Request, echo: dict | None = None, code: int = 200):
    ctx = common.base_ctx(request, "awards")
    held = common.held_page(request, ctx, "Awards", "Award voting")
    if held:
        return held
    is_admin = auth.is_admin(request)
    ident = auth.approved_identity(request)
    voter = ident["discord_id"] if ident else None
    mine = awards.my_votes(voter)
    items = []
    for a in awards.all_awards():
        show_results = bool(is_admin or not a["is_open"])
        items.append({
            "id": a["id"], "slug": a["slug"], "title": a["title"], "kind": a["kind"],
            "is_open": a["is_open"], "options": awards.targets(a["kind"]),
            "my_vote": mine.get(a["id"]),
            "results": awards.results(a) if show_results else None,
            "total": awards.total_votes(a["id"]),
            "show_results": show_results,
        })
    ctx.update(awards=items, is_admin=is_admin,
               can_vote=ident is not None, logged_in=ctx["session_user"] is not None,
               awaiting_approval=ident is None and ctx["ident"] is not None, echo=echo)
    return templates.TemplateResponse(request, "awards.html", ctx, status_code=code)


@router.post("/awards/vote", name="award_vote")
async def award_vote(request: Request):
    ident = auth.approved_identity(request)
    if not ident:
        if auth.current_identity(request):
            raise HTTPException(403, "Voting opens once staff approve your team.")
        raise HTTPException(401, "Linked Discord login required")
    f = await request.form()
    aid = parse.as_int(f.get("award_id"))
    tid = parse.as_int(f.get("target_id"))
    if aid is None:
        raise HTTPException(400, "An award id is required.")
    if tid is None:
        return _awards_view(request, {"form": f"award:{aid}",
                                      "error": "Choose who gets your vote."}, 400)
    try:
        awards.cast_vote(aid, ident["discord_id"], tid)
    except (KeyError, ValueError) as e:
        msg = e.args[0] if e.args else str(e)
        return _awards_view(request, {"form": f"award:{aid}", "error": msg, "target_id": tid}, 400)
    return RedirectResponse(request.url_for("awards"), status_code=303)


@router.post("/admin/awards/add", name="award_add")
async def award_add(request: Request):
    auth.require_admin(request)
    f = await request.form()
    title = (f.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "Give the award a title.")
    slug = _SAFE.sub("-", (f.get("slug") or title).strip().lower())[:48] or "award"
    kind = "team" if (f.get("kind") == "team") else "player"
    try:
        new = db.execute_all([
            ("INSERT INTO lan_awards (edition, slug, title, kind, sort_order) "
             "VALUES (%s,%s,%s,%s,%s)",
             (edition(), slug, title[:96], kind, parse.as_int(f.get("sort_order"), 0))),
            admin_audit.stmt_request(request, "award_add", f"award:{slug}", None,
                                     f"{title[:96]} ({kind})"),
        ])
    except db.IntegrityError:
        raise HTTPException(400, f"An award called {title[:96]} already exists.")
    return common.done(request, "awards", f"Added {title[:96]}. Voting is closed until you open it.", at=f"award-{new}")


@router.post("/admin/awards/toggle", name="award_toggle")
async def award_toggle(request: Request):
    """Open or close voting on one category, for any staff. Closing reveals the
    result to everyone, so each flip is logged with what it replaced."""
    auth.require_admin(request)
    f = await request.form()
    aid = parse.as_int(f.get("award_id"))
    if aid is None:
        raise HTTPException(400, "An award id is required.")
    prior = db.query_one("SELECT title, is_open FROM lan_awards WHERE id=%s AND edition=%s",
                         (aid, edition()))
    if prior is None:  # the UPDATE matches nothing; a row would assert a flip that never happened
        return common.done(request, "awards", "That award is not on the list any more. Nothing changed.", ok=False)
    was = "open" if prior["is_open"] else "closed"
    db.execute_all([
        ("UPDATE lan_awards SET is_open = 1 - is_open WHERE id=%s AND edition=%s",
         (aid, edition())),
        admin_audit.stmt_request(request, "award_toggle", f"award:{aid}",
                                 was, "closed" if prior["is_open"] else "open"),
    ])
    now = "closed, and its result shows to everyone" if prior["is_open"] else "open"
    return common.done(request, "awards", f"Voting on {prior['title']} is {now}.", at=f"award-{aid}")


@router.post("/admin/awards/delete", name="award_delete")
async def award_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    aid = parse.as_int(f.get("award_id"))
    if aid is None:
        raise HTTPException(400, "An award id is required.")
    prior = db.query_one("SELECT title FROM lan_awards WHERE id=%s AND edition=%s",
                         (aid, edition()))
    if prior is None:
        return common.done(request, "awards", "That award was already gone.", ok=False)
    db.execute_all([
        ("DELETE FROM lan_award_votes WHERE award_id=%s", (aid,)),
        ("DELETE FROM lan_awards WHERE id=%s AND edition=%s", (aid, edition())),
        admin_audit.stmt_request(request, "award_delete", f"award:{aid}",
                                 prior["title"], None),
    ])
    return common.done(request, "awards", f"Deleted {prior['title']} and its votes.")


# ── photo gallery ────────────────────────────────────────────────────────
PHOTO_RESULT = "photo_result"
PHOTOS_AT_ONCE = 20


@router.get("/gallery", name="gallery")
def gallery_page(request: Request):
    ctx = common.base_ctx(request, "gallery")
    held = common.held_page(request, ctx, "Photos", "Photos")
    if held:
        return held
    # Admins see the upload audit (who + IP); the roster name resolves it where
    # the uploader is on a team, otherwise the stored Discord name stands in.
    rows = db.query_all(
        "SELECT ph.*, (SELECT p.display_name FROM lan_players p "
        "              WHERE p.discord_id = ph.uploaded_by AND p.edition = ph.edition "
        "              ORDER BY p.id DESC LIMIT 1) "
        "       AS roster_name FROM lan_photos ph WHERE ph.edition=%s "
        "AND ph.stored_name <> 'pending' ORDER BY ph.uploaded_at DESC, ph.id DESC", (edition(),)
    )
    staff = auth.is_admin(request)
    ctx.update(photos=rows, can_upload=_may_post_photos(request),
               awaiting_approval=ctx["ident"] is not None and not _may_post_photos(request),
               is_admin=staff,
               max_mb=settings.photo_max_bytes // (1024 * 1024), max_files=PHOTOS_AT_ONCE,
               photo_result=request.session.pop(PHOTO_RESULT, None))
    if staff:
        ctx.update(takedowns(), takedowns_shown=True)
    return templates.TemplateResponse(request, "gallery.html", ctx)


def takedowns() -> dict:
    """Photo takedown requests for the staff block on Photos: open ones first,
    handled ones kept for the record. Read only for staff; players never see it."""
    rows = db.query_all(
        "SELECT r.*, ph.stored_name, ph.caption "
        "FROM lan_photo_removal_requests r LEFT JOIN lan_photos ph ON ph.id = r.photo_id "
        "ORDER BY r.status = 'handled', r.created_at DESC"
    )
    return {"takedowns_open": [r for r in rows if r["status"] == "pending"],
            "takedowns_handled": [r for r in rows if r["status"] != "pending"]}


def _may_post_photos(request: Request) -> bool:
    """Players on an approved team in this edition, and staff. The gallery is
    public the moment a photo lands, so a roster row nobody reviewed cannot post."""
    if auth.session_user(request) is None:
        return False
    return auth.is_admin(request) or auth.approved_identity(request) is not None


def _check_photo_limits(discord_id) -> None:
    r = db.query_one(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(uploaded_at > NOW() - INTERVAL 1 HOUR), 0) AS last_hour "
        "FROM lan_photos WHERE uploaded_by=%s AND edition=%s", (discord_id, edition())) or {}
    if int(r.get("last_hour") or 0) >= PHOTOS_PER_HOUR:
        raise HTTPException(429, f"That is {PHOTOS_PER_HOUR} photos this hour; try again later.")
    if int(r.get("total") or 0) >= PHOTOS_PER_ACCOUNT:
        raise HTTPException(429, f"You have posted {PHOTOS_PER_ACCOUNT} photos, the most one "
                                 "account can. Ask staff if you have more.")


@router.post("/gallery/upload", name="gallery_upload")
async def gallery_upload(request: Request, file: list[UploadFile] = File(...), caption: str = Form(""),
                         edition_key: str = Form("", alias="edition")):
    common.require_running_edition(edition_key)
    su = auth.session_user(request)
    if not su:
        raise HTTPException(403, "Sign in with Discord to post photos.")
    if not _may_post_photos(request):
        if auth.current_identity(request):
            raise HTTPException(403, "Photo uploads open once staff approve your team.")
        raise HTTPException(403, "Photo uploads are open to players on approved teams and staff.")
    if len(file) > PHOTOS_AT_ONCE:
        raise HTTPException(400, f"Send at most {PHOTOS_AT_ONCE} photos at a time.")
    if len(file) == 1:
        pid = await _store_photo(request, su, file[0], caption)
        if common.wants_json(request):
            return JSONResponse({"ok": True, "id": pid})
        return _photos_back(request, "Posted your photo.")
    ids, refused = [], []
    for one in file:  # a bad file in the batch must not cost the good ones
        try:
            ids.append(await _store_photo(request, su, one, caption))
        except HTTPException as e:
            refused.append(f"{(one.filename or 'a file')[:60]}: {e.detail}")
    if common.wants_json(request):
        return JSONResponse({"ok": not refused, "ids": ids, "refused": refused},
                            status_code=200 if ids else 400)
    text = f"Posted {len(ids)} photo{'' if len(ids) == 1 else 's'}."
    if refused:
        more = f" and {len(refused) - 5} more" if len(refused) > 5 else ""
        text += f" Not posted: {'; '.join(refused[:5])}{more}"
    return _photos_back(request, text, ok=not refused)


def _photos_back(request: Request, text: str, ok: bool = True) -> RedirectResponse:
    request.session[PHOTO_RESULT] = {"text": text[:900], "ok": ok}
    return RedirectResponse(request.url_for("gallery"), status_code=303)


async def _store_photo(request: Request, su: dict, file: UploadFile, caption: str) -> int:
    """Check, strip and file one image. Returns its id; raises HTTPException with the reason."""
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in _IMG_EXT:
        raise HTTPException(400, "Image must be jpg, png, webp, or gif.")
    if not auth.is_admin(request):
        _check_photo_limits(su["discord_id"])
    limit_mb = settings.photo_max_bytes // (1024 * 1024)
    try:
        tmp, size = await run_in_threadpool(
            uploads.spool, file.file, settings.photo_dir, settings.photo_max_bytes)
    except uploads.TooLarge:
        raise HTTPException(413, f"Image exceeds the {limit_mb} MB limit.")
    try:
        if not size:
            raise HTTPException(400, "Empty file.")
        checked = await run_in_threadpool(photos.image_check, tmp)
        if checked is None:
            raise HTTPException(503, "Photo uploads are paused: the image check is unavailable.")
        if not checked:
            raise HTTPException(400, "That file is not a readable jpg, png, webp or gif image.")
        try:
            # Photos are public, and a phone's EXIF carries where it was taken.
            await run_in_threadpool(photos.strip_metadata, tmp)
        except Exception:
            raise HTTPException(400, "That image could not be processed. Try saving it again, or as a jpg.")
        ext = await run_in_threadpool(photos.detected_ext, tmp)
        if ext is None:
            raise HTTPException(400, "That file is not a readable jpg, png, webp or gif image.")
        pid = db.execute(
            "INSERT INTO lan_photos (edition, stored_name, caption, uploaded_by, uploaded_ip, "
            "uploaded_name) VALUES (%s,%s,%s,%s,%s,%s)",
            (edition(), "pending", (caption or "").strip()[:200] or None,
             su["discord_id"], common.client_ip(request), (su.get("discord_name") or "")[:64] or None),
        )
        stored = f"{pid:06d}.{ext}"
        try:
            await run_in_threadpool(uploads.place, tmp, Path(settings.photo_dir) / stored)
        except BaseException:
            db.execute("DELETE FROM lan_photos WHERE id=%s", (pid,))
            raise
    finally:
        await run_in_threadpool(uploads.discard, tmp)
    db.execute("UPDATE lan_photos SET stored_name=%s WHERE id=%s", (stored, pid))
    await run_in_threadpool(photos.make, stored)
    return pid


@router.get("/gallery/{photo_id}/img", name="gallery_img")
def gallery_img(photo_id: int):
    row = db.query_one("SELECT stored_name FROM lan_photos WHERE id=%s", (photo_id,))
    if not row or not row["stored_name"] or row["stored_name"] == "pending":
        raise HTTPException(404, "Not found.")
    path = Path(settings.photo_dir) / row["stored_name"]
    if not path.is_file():
        raise HTTPException(404, "Stored file missing.")
    ext = row["stored_name"].rsplit(".", 1)[-1].lower()
    return FileResponse(str(path), media_type=_IMG_EXT.get(ext, "application/octet-stream"))


@router.get("/gallery/{photo_id}/thumb", name="gallery_thumb")
def gallery_thumb(photo_id: int):
    """The grid's image. 404 when none was generated — the caller falls back to
    the original rather than showing a hole."""
    row = db.query_one("SELECT stored_name FROM lan_photos WHERE id=%s", (photo_id,))
    if not row or not photos.has_thumb(row["stored_name"]):
        raise HTTPException(404, "No thumbnail.")
    return FileResponse(str(photos.thumb_path(row["stored_name"])), media_type="image/jpeg")


@router.post("/admin/gallery/delete", name="gallery_delete")
async def gallery_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("photo_id"))
    if pid is None:
        raise HTTPException(400, "A photo id is required.")
    row = db.query_one(
        "SELECT stored_name, caption, uploaded_by FROM lan_photos WHERE id=%s", (pid,))
    if row is None:  # already gone; the file unlink and the DELETE both no-op
        common.say(request, "That photo was already gone.", ok=False)
        return RedirectResponse(_gallery_back(request, f), status_code=303)
    if row["stored_name"]:
        for p in (Path(settings.photo_dir) / row["stored_name"],
                  photos.thumb_path(row["stored_name"])):
            if p.is_file():
                p.unlink()
    # Taking down someone else's upload is a decision about them, so the row
    # carries who posted it — the photo itself is gone from disk by now.
    db.execute_all([
        ("DELETE FROM lan_photos WHERE id=%s", (pid,)),
        admin_audit.stmt_request(
            request, "photo_delete", f"photo:{pid}",
            f"{row['stored_name'] or '?'} / {row['caption'] or '-'} / "
            f"uploaded by {row['uploaded_by'] or '-'}", None),
    ])
    common.say(request, "Photo removed.")
    return RedirectResponse(_gallery_back(request, f), status_code=303)


def _gallery_back(request: Request, form) -> str:
    """Back to Photos; to the takedown block when the button was pressed there."""
    url = str(request.url_for("gallery"))
    return url + "#takedowns" if form.get("from") == "takedowns" else url
