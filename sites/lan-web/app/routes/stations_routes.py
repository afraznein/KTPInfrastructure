"""'Now Playing' station board — public view (connect gated to logged-in,
password to admins) + inline admin CRUD on the same page. Stations and streams
are the running edition's; an id from another edition matches nothing."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import admin_audit, auth, common, db, parse, seeding, stations
from . import public
from ..config import edition
from ..templating import templates

router = APIRouter()

STATUSES = ("idle", "live", "done")


@router.get("/stations", name="stations")
def stations_page(request: Request):
    ctx = common.base_ctx(request, "stations")
    held = common.held_page(request, ctx, "Servers", "The server board")
    if held:
        return held
    rows = stations.get_stations()
    try:
        on = stations.assigned({
            "schedule": seeding.reveal_schedule(ctx["is_admin"], seeding.is_published("schedule_sat_published")),
            "bracket": seeding.reveal_schedule(ctx["is_admin"], seeding.is_published("schedule_sun_published"))})
    except Exception:
        on = {}  # the connect lines still show
    for place, row in enumerate(rows, 1):
        row["number"] = stations.number(row, place)
        row["match"] = on.get(row["number"])
    ctx.update(
        stations=rows,
        statuses=STATUSES,
        streams=db.query_all("SELECT * FROM lan_streams WHERE edition=%s "
                             "ORDER BY live DESC, sort_order, id", (edition(),)),
        logged_in=ctx["session_user"] is not None,
        is_admin=auth.is_admin(request),
        preview=seeding.get_setting("preview_banner") == "1",
        feed_servers=[f["server"] for f in public.watch_feeds()],
        pinned_server=public.pinned_server(),
        auto_refresh=30,  # projector/spectator board — refresh for non-admins
    )
    return templates.TemplateResponse(request, "stations.html", ctx)


def _fields(f):
    status = (f.get("status") or "idle").strip()
    return (
        (f.get("label") or "").strip(),
        (f.get("connect") or "").strip() or None,
        (f.get("password") or "").strip() or None,
        (f.get("now_playing") or "").strip() or None,
        status if status in STATUSES else "idle",
        parse.as_int(f.get("sort_order"), 0),
    )


@router.post("/admin/station/add", name="station_add")
async def station_add(request: Request):
    auth.require_admin(request)
    label, connect, password, now_playing, status, sort_order = _fields(await request.form())
    if not label:
        raise HTTPException(400, "Give the server a name.")
    new = db.execute_all([
        ("INSERT INTO lan_stations (edition, label, connect, password, now_playing, status, "
         "sort_order) VALUES (%s,%s,%s,%s,%s,%s,%s)",
         (edition(), label, connect, password, now_playing, status, sort_order)),
        admin_audit.stmt_request(request, "station_add", f"station:{label}", None,
                                 f"{label} / {connect or '-'}"),
    ])
    return common.done(request, "stations", f"Added {label}.", at=f"server-{new}")


@router.post("/admin/station/edit", name="station_edit")
async def station_edit(request: Request):
    auth.require_admin(request)
    f = await request.form()
    sid = parse.as_int(f.get("station_id"))
    if sid is None:
        raise HTTPException(400, "A station id is required.")
    label, connect, password, now_playing, status, sort_order = _fields(f)
    if not label:
        raise HTTPException(400, "Give the server a name.")
    prior = db.query_one("SELECT label, connect, status FROM lan_stations WHERE id=%s AND edition=%s",
                         (sid, edition()))
    if prior is None:  # nothing to edit; a row would assert a change that never happened
        return common.done(request, "stations", "That server is not on the list any more. Nothing changed.", ok=False)
    # The password is left out of both notes: the audit log is wider than the station page.
    db.execute_all([
        ("UPDATE lan_stations SET label=%s, connect=%s, password=%s, now_playing=%s, status=%s, "
         "sort_order=%s WHERE id=%s AND edition=%s",
         (label, connect, password, now_playing, status, sort_order, sid, edition())),
        admin_audit.stmt_request(
            request, "station_edit", f"station:{sid}",
            f"{prior['label'] or '?'} / {prior['connect'] or '-'} / {prior['status']}",
            f"{label} / {connect or '-'} / {status}"),
    ])
    return common.done(request, "stations", f"Saved {label}.", at=f"server-{sid}")


@router.post("/admin/station/delete", name="station_delete")
async def station_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    sid = parse.as_int(f.get("station_id"))
    if sid is None:
        raise HTTPException(400, "A station id is required.")
    prior = db.query_one("SELECT label, connect FROM lan_stations WHERE id=%s AND edition=%s",
                         (sid, edition()))
    if prior is None:  # already gone; a row would assert a delete that never ran
        return common.done(request, "stations", "That server was already gone.", ok=False)
    db.execute_all([
        ("DELETE FROM lan_stations WHERE id=%s AND edition=%s", (sid, edition())),
        admin_audit.stmt_request(request, "station_delete", f"station:{sid}",
                                 f"{prior['label'] or '?'} / {prior['connect'] or '-'}", None),
    ])
    return common.done(request, "stations", f"Deleted {prior['label'] or 'the server'}.")


# ── caster / stream links ────────────────────────────────────────────────
def _stream_fields(f):
    return (
        (f.get("label") or "").strip()[:80],
        (f.get("url") or "").strip()[:255],
        (f.get("caster") or "").strip()[:80] or None,
        1 if f.get("live") else 0,
        parse.as_int(f.get("sort_order"), 0),
    )


@router.post("/admin/stream/add", name="stream_add")
async def stream_add(request: Request):
    auth.require_admin(request)
    label, url, caster, live, order = _stream_fields(await request.form())
    if not label or not url:
        raise HTTPException(400, "Give the stream a name and a link.")
    db.execute(
        "INSERT INTO lan_streams (edition, label, url, caster, live, sort_order) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (edition(), label, url, caster, live, order),
    )
    return common.done(request, "stations", f"Added the stream {label}.", at="streams")


@router.post("/admin/stream/edit", name="stream_edit")
async def stream_edit(request: Request):
    auth.require_admin(request)
    f = await request.form()
    stream_id = parse.as_int(f.get("stream_id"))
    if stream_id is None:
        raise HTTPException(400, "A stream id is required.")
    label, url, caster, live, order = _stream_fields(f)
    if not label or not url:
        raise HTTPException(400, "Give the stream a name and a link.")
    db.execute(
        "UPDATE lan_streams SET label=%s, url=%s, caster=%s, live=%s, sort_order=%s "
        "WHERE id=%s AND edition=%s",
        (label, url, caster, live, order, stream_id, edition()),
    )
    return common.done(request, "stations", f"Saved the stream {label}.", at="streams")


@router.post("/admin/stream/delete", name="stream_delete")
async def stream_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    stream_id = parse.as_int(f.get("stream_id"))
    if stream_id is None:
        raise HTTPException(400, "A stream id is required.")
    prior = db.query_one("SELECT label, url FROM lan_streams WHERE id=%s AND edition=%s",
                         (stream_id, edition()))
    if prior is None:  # already gone; a row would assert a delete that never ran
        return common.done(request, "stations", "That stream was already gone.", ok=False, at="streams")
    db.execute_all([
        ("DELETE FROM lan_streams WHERE id=%s AND edition=%s", (stream_id, edition())),
        admin_audit.stmt_request(request, "stream_delete", f"stream:{stream_id}",
                                 f"{prior['label'] or '?'} / {prior['url'] or '-'}", None),
    ])
    return common.done(request, "stations", f"Deleted the stream {prior['label'] or prior['url']}.", at="streams")


@router.post("/admin/stream/featured", name="stream_featured")
async def stream_featured(request: Request):
    """Which server's match /watch puts above the stream; empty leaves it to the page."""
    auth.require_admin(request)
    f = await request.form()
    raw = (f.get("server") or "").strip()
    server = parse.as_int(raw) if raw else None
    if raw and server not in [x["server"] for x in public.watch_feeds()]:
        raise HTTPException(400, "Pick one of this edition's servers, or automatic.")
    prior = public.pinned_server()
    if prior != server:
        db.execute_all([
            seeding.set_setting_stmt(public.featured_key(), server or ""),
            admin_audit.stmt_request(request, "featured_server", "watch",
                                     str(prior) if prior else "auto", str(server) if server else "auto"),
        ])
    now = f"Server {server}" if server else "automatic"
    return common.done(request, "stations", f"The main stream on Watch is {now}.", at="streams")
