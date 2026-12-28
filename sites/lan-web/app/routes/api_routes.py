"""JSON for the site's own front-end: session state, the gallery, the demo
archive, and the photo takedown request that queues staff work.

The three GETs are public, so each names the columns it returns — the uploader's
Discord id and IP are admin-only on the pages and must not travel with them."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .. import (admin_audit, auth, awards, caching, common, db, demos, home_feed, match_stats,
                notify, parse, photos, seeding, stat_awards)
from ..config import asked_edition, canonical_edition, settings
from ..config import edition as running_edition

router = APIRouter()


@router.get("/api/session", name="api_session")
def api_session(request: Request):
    """Who is signed in and what they may attach a demo to. Always 200 — signed
    out is a state, not an error."""
    su = auth.session_user(request)
    ident = auth.current_identity(request) if su else None
    approved = auth.approved_identity(request) if ident else None
    return {
        "logged_in": su is not None,
        # Snowflakes overflow JavaScript's safe-integer range, so they ship quoted.
        "discord_id": str(su["discord_id"]) if su else None,
        "discord_name": su["discord_name"] if su else None,
        "linked": ident is not None,
        "display_name": ident["display_name"] if ident else None,
        "team_id": ident["team_id"] if ident else None,
        "team_name": ident["team_name"] if ident else None,
        # The static pages' header shows "(CPT)" as lan-web's does.
        "is_captain": bool(ident and ident["is_captain"]),
        "is_admin": auth.is_admin(request),
        "is_owner": auth.is_owner(request),
        # The gallery's upload rule: an approved team in this edition, or staff.
        "can_post_photos": su is not None and (approved is not None or auth.is_admin(request)),
        "matches": demos.team_matches(approved["team_id"]) if approved else [],
        # Draft/scrim/12-man demos belong to no bracket match, so they are their
        # own list rather than being mixed into the uploader's fixtures.
        "categories": demos.generic_options() if approved else [],
        # The static home shows it as lan-web's pages do, under the same publish gates.
        "next_match": _next_match(request) if ident else None,
    }


def _next_match(request: Request) -> dict | None:
    from .auth_routes import _next_match as block
    nm = block(request)
    if not nm:
        return None
    return {
        **{k: nm[k] for k in ("stage", "label", "opponent", "time", "server", "map")},
        "url": f"{request.url_for(nm['page']).path}#{nm['anchor']}",
        "report": bool(nm["report"]),
        "veto_url": request.url_for("veto", mkey=nm["veto"]).path if nm["veto"] else None,
    }


# The answer is the same for every visitor, so a shared cache may hold it briefly.
HOME_CACHE = f"public, max-age={home_feed.TTL_SECONDS * 2}"


@router.get("/api/home", name="api_home")
def api_home(request: Request):
    """The home page's live part: the running edition's listed teams, places
    taken against the cap, its latest news, and the dates, venue, fee and close
    date staff set. A failed read is a 503 the page
    falls back from, never an empty field that reads as nobody entered."""
    try:
        snap = home_feed.snapshot()
    except Exception:
        return JSONResponse({"error": "unavailable"}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    news_path = request.url_for("announcements").path
    body = {
        **{k: snap[k] for k in ("edition", "taken", "cap", "left", "pending",
                                 "registration_open", "phase", "stage")},
        "teams": [{"name": t["name"], "tag": t["tag"] or None,
                   "url": request.url_for("team", team_id=t["id"]).path}
                  for t in snap["teams"]],
        "news": [{"title": n["title"], "date": n["date"],
                  "url": f"{news_path}#a{n['id']}"} for n in snap["news"]],
        "event": snap["event"],
    }
    if caching.SESSION_COOKIE in request.cookies:
        # The session middleware re-issues the cookie on this response, and a
        # shared copy must never carry it; the cache middleware marks it private.
        return JSONResponse(body)
    return JSONResponse(body, headers={"Cache-Control": HOME_CACHE, "Vary": "Cookie"})


def _edition_param(raw: str) -> str:
    """?edition= as an edition key, the running one when absent. The archive
    pages name theirs, so they keep reading their own rows once the next event
    is running."""
    try:
        return asked_edition(raw)
    except ValueError:
        raise HTTPException(400, "Not an edition.")


@router.get("/api/photos", name="api_photos")
def api_photos(request: Request, edition: str = ""):
    """One edition's gallery photos, newest first."""
    ed = _edition_param(edition)
    rows = db.query_all(
        "SELECT ph.id, ph.stored_name, ph.caption, ph.uploaded_at, "
        "       COALESCE((SELECT p.display_name FROM lan_players p "
        "                 WHERE p.discord_id = ph.uploaded_by AND p.edition = ph.edition "
        "                 ORDER BY p.id DESC LIMIT 1), "
        "                ph.uploaded_name) AS credit "
        "FROM lan_photos ph WHERE ph.edition=%s AND ph.stored_name <> 'pending' "
        "ORDER BY ph.uploaded_at DESC, ph.id DESC", (ed,)
    )
    out = []
    for r in rows:
        item = {"id": r["id"],
                "url": request.url_for("gallery_img", photo_id=r["id"]).path,
                "caption": r["caption"],
                "credit": r["credit"],
                "uploaded_at": r["uploaded_at"]}
        # Only advertised when the file is really there, so the grid never
        # points at a 404 — no thumbnail simply means it loads the original.
        if photos.has_thumb(r["stored_name"]):
            item["thumb_url"] = request.url_for("gallery_thumb", photo_id=r["id"]).path
        out.append(item)
    return out


@router.get("/api/demos", name="api_demos")
def api_demos(request: Request, edition: str = ""):
    """One edition's uploaded demos, newest first."""
    ed = _edition_param(edition)
    return [
        {"id": d["id"],
         "alias": d["alias"],
         "team_name": d["team_name"],
         "match_label": d["match_label"],
         "note": d["note"],
         "size_bytes": d["size_bytes"],
         "uploaded_at": d["uploaded_at"],
         "download_url": request.url_for("demos_download", demo_id=d["id"]).path}
        for d in demos.listing(ed=ed)
    ]


async def _reason(request: Request) -> str:
    """The body's reason. A malformed body is a missing reason, not a 500."""
    try:
        body = await request.json()
    except Exception:
        return ""
    return (body.get("reason") or "").strip() if isinstance(body, dict) else ""


# Each request pings the operator; one hour's worth from one account is plenty.
REMOVALS_PER_HOUR = 5


def _removal_message(request: Request, photo: dict, su: dict, reason: str) -> str:
    """Everything staff need to act without opening the database."""
    ping = (settings.photo_report_ping_user_id or "").strip()
    head = f"<@{ping}> " if parse.is_snowflake(ping) else ""
    lines = [
        f"{head}\U0001f5bc\ufe0f **Photo removal request**",
        f"Photo #{photo['id']} — "
        f"{common.outbound_url(request, 'gallery_img', photo_id=photo['id'])}",
    ]
    if photo["caption"]:
        lines.append(f"Caption: {notify.md(photo['caption'])}")
    lines += [
        f"From: {notify.md(su['discord_name'] or 'unknown')} (discord {su['discord_id']})",
        f"Reason: {notify.md(reason) or '(none given)'}",
        f"When: {common.now_local()}",
        f"Queue: {common.outbound_url(request, 'gallery')}#takedowns",
    ]
    return "\n".join(lines)


@router.post("/api/photos/{photo_id}/removal-request", name="photo_removal_request")
async def photo_removal_request(request: Request, photo_id: int):
    """Ask staff to take a photo down. Any signed-in Discord account may ask;
    the same person asking again for the same photo inside a day is refused so
    staff aren't re-pinged.

    The row is written before the Discord post and the post can't fail the
    request — `notified` is what separates delivered from merely recorded."""
    su = auth.session_user(request)
    if not su:
        raise HTTPException(403, "Sign in with Discord to request a removal.")
    photo = db.query_one("SELECT id, caption FROM lan_photos WHERE id=%s", (photo_id,))
    if not photo:
        raise HTTPException(404, "No such photo.")
    if db.query_one(
        "SELECT id FROM lan_photo_removal_requests WHERE photo_id=%s AND requested_by=%s "
        "AND created_at > NOW() - INTERVAL 1 DAY LIMIT 1",
        (photo_id, su["discord_id"]),
    ):
        raise HTTPException(429, "You've already asked us to take this photo down — staff have it.")
    asked = db.query_one(
        "SELECT COUNT(*) AS n FROM lan_photo_removal_requests "
        "WHERE requested_by=%s AND created_at > NOW() - INTERVAL 1 HOUR", (su["discord_id"],))
    if asked and asked["n"] >= REMOVALS_PER_HOUR:
        raise HTTPException(429, "That's a lot of removal requests for one hour — staff have "
                                 "the ones you sent. Try again later, or message staff.")
    reason = (await _reason(request))[:500]
    db.execute(
        "INSERT INTO lan_photo_removal_requests "
        "(photo_id, requested_by, requested_name, reason, requested_ip) VALUES (%s,%s,%s,%s,%s)",
        (photo_id, su["discord_id"], (su["discord_name"] or "")[:64] or None,
         reason or None, common.client_ip(request)),
    )
    notified = await run_in_threadpool(
        notify.post_relay,
        settings.photo_report_channel_id,
        _removal_message(request, photo, su, reason),
        settings.photo_report_ping_user_id,
    )
    return {"ok": True, "notified": notified}


@router.get("/api/awards", name="api_awards")
def api_awards(request: Request, edition: str = ""):
    """Open ballots, the whole roster to pick from, and this voter's choices.

    The roster is returned once rather than per award: every voted category is
    player-kind, and the site's published shortlists are an argued starting
    point, not the selectable set — a third of those names are in-game aliases
    that resolve to no roster row, so restricting the options to them would
    drop real people from the ballot without saying so.

    ?edition= names an archived edition's ballot: its results, read-only, with
    no roster and no votes to cast."""
    ed = _edition_param(edition)
    running = ed == running_edition()
    ident = auth.approved_identity(request) if running else None
    mine = awards.my_votes(ident["discord_id"]) if ident else {}
    master = auth.is_master_admin(request)
    # One roster count for the whole response rather than one per category.
    eligible = awards.eligible_voters() if master and running else None
    out = []
    for a in awards.all_awards(ed):
        row = {"id": a["id"], "slug": a["slug"], "title": a["title"],
               "kind": a["kind"], "is_open": bool(a["is_open"]),
               "my_vote": mine.get(a["id"])}
        # A tally while voting is live would sway it, so results publish only
        # once the category is closed — the same rule the staff page uses.
        if not a["is_open"]:
            row["results"] = awards.results(a)
            row["total"] = awards.total_votes(a["id"])
        elif master:
            # Turnout, never standings: masters are themselves rostered voters,
            # so a running order would sway the vote it is meant to measure.
            # Everyone else is sent no count at all, not one the page hides.
            row["turnout"] = awards.turnout(a["id"], eligible)
        out.append(row)
    return {
        "logged_in": auth.session_user(request) is not None,
        "can_vote": ident is not None,
        "is_owner": auth.is_owner(request),
        "players": awards.targets("player") if running else [],
        "awards": out,
    }


@router.post("/api/awards/{award_id}/close", name="api_award_close")
def api_award_close(request: Request, award_id: int):
    """End voting in one category. Any staff, and one-way from here — results
    publish the moment it closes, so reopening is a staff-page decision."""
    auth.require_admin(request)
    aw = db.query_one("SELECT id, slug, is_open FROM lan_awards WHERE id=%s AND edition=%s",
                      (award_id, running_edition()))
    if not aw:
        raise HTTPException(404, "No such award.")
    if not aw["is_open"]:
        return {"ok": True, "slug": aw["slug"], "already_closed": True}
    # One-way and it publishes a result, so it is the action that most needs a
    # record. Logged only on the real transition -- a repeat close returns above.
    db.execute_all([
        ("UPDATE lan_awards SET is_open=0 WHERE id=%s AND edition=%s AND is_open=1",
         (award_id, running_edition())),
        admin_audit.stmt_request(request, "award_close", aw["slug"], 1, 0),
    ])
    return {"ok": True, "slug": aw["slug"], "already_closed": False}


@router.post("/api/awards/vote", name="api_award_vote")
async def api_award_vote(request: Request):
    """One vote per voter per category; re-voting replaces the previous choice."""
    ident = auth.approved_identity(request)
    if not ident:
        if auth.current_identity(request):
            raise HTTPException(403, "Voting opens once staff approve your team.")
        raise HTTPException(403, "Voting is for players on a roster — sign in with the "
                                 "Discord account staff linked to your roster entry.")
    try:
        body = await request.json()
        award_id, target_id = int(body["award_id"]), int(body["target_id"])
    except Exception:
        raise HTTPException(400, "Pick a category and a player.")
    try:
        awards.cast_vote(award_id, ident["discord_id"], target_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, "award_id": award_id, "target_id": target_id}


async def _json_body(request: Request) -> dict:
    """The request body as a dict. A malformed one is an empty body, which the
    caller then rejects as a missing field rather than a 500."""
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def _field(body: dict, key: str, limit: int) -> str:
    return str(body.get(key) or "").strip()[:limit]


def _flag(body: dict, key: str) -> bool:
    """A JSON bool, or the string a form-ish client sends instead — bool("false")
    is True, and an untick that silently ticks is the wrong way to be wrong."""
    v = body.get(key)
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(v)


@router.get("/api/awards/candidates", name="api_award_candidates")
def api_award_candidates(request: Request, edition: str = "", match: str = ""):
    """The generated award board: who won what, and by how much.

    An unpublished board answers with no award data at all — not data the page
    is trusted to hide. The gate is checked before anything is read, so an
    unpublished dataset is never one view-source away. Staff see every
    candidate the build produced, published or not.

    A per-match request rides that edition's stats rule, because those records
    are a readout of the scoreboard they sit under on the same page and the two
    must never disagree about being visible. The weekend board waits for the
    tick and for the `awards_published` row of the edition it was asked for."""
    staff = auth.is_admin(request)
    match_key = (match or "").strip()
    edition = canonical_edition((edition or "").strip())
    published = (seeding.stats_public(edition) if match_key
                 else seeding.is_published("awards_published", edition or None))
    if not (staff or published):
        return {"published": False, "awards": []}
    if not edition:
        raise HTTPException(400, "An edition is required.")
    master = staff and auth.is_master_admin(request)
    return {
        "published": published,
        "is_staff": staff,
        "edition": edition,
        "awards": stat_awards.board(edition, match_key, staff=staff,
                                    voter=request.session.get(auth.SESSION_ID),
                                    master=master),
    }


@router.get("/api/stats/match/{match_key}", name="api_match_stats")
def api_match_stats(request: Request, match_key: str):
    """One match's scoreboard, per player, per half and totalled.

    Per-match pages are static shells that fetch this, which is the whole
    reason they can be gated: an unpublished board is not baked into fifty-odd
    files. A past edition's match is public; the running edition's waits for
    its flag. Unpublished answers with no rows at all — only the match's edition
    is read before the gate, never its scoreboard. Staff see it whatever the
    flag says.

    A key no match owns is a 404. A match with an empty scoreboard is a 200
    with no players, and the page has to say something different about each."""
    staff = auth.is_admin(request)
    m = match_stats.match(match_key.strip())
    published = seeding.stats_public(m["edition"] if m else None)
    if not (staff or published):
        return {"published": False, "match": None, "players": []}
    if not m:
        raise HTTPException(404, "No such match.")
    players = match_stats.scoreboard(m)
    return {
        "published": published,
        "is_staff": staff,
        "match": match_stats.header(m, players),
        "players": players,
        "sources": match_stats.SOURCES,
    }


@router.post("/api/awards/staff-vote", name="api_award_staff_vote")
async def api_award_staff_vote(request: Request):
    """Nominate an award, or withdraw the nomination. Any staff member.

    Its own path rather than /api/awards/vote, which is the players' live
    ballot on a different table entirely."""
    actor = auth.require_admin(request)
    body = await _json_body(request)
    edition = canonical_edition(_field(body, "edition", 32))
    slug = _field(body, "slug", 48)
    if not edition or not slug:
        raise HTTPException(400, "An edition and an award slug are required.")
    match_key = _field(body, "match_key", 64)
    voted = _flag(body, "voted")
    if not stat_awards.award_type(slug):
        raise HTTPException(404, "No such award.")
    was = stat_awards.vote_state(edition, slug, match_key, actor)
    db.execute_all([
        stat_awards.set_vote_stmt(edition, slug, match_key, voted, actor),
        admin_audit.stmt_request(request, "award_staff_vote",
                                 stat_awards.ref(edition, slug, match_key),
                                 int(was), int(voted)),
    ])
    return {"ok": True, "voted": voted}


@router.post("/api/awards/select", name="api_award_select")
async def api_award_select(request: Request):
    """Tick an award onto the public board, or take it back off.

    Master admins only — a staff nomination is a vote, not a publish."""
    actor = auth.require_master_admin(request)
    body = await _json_body(request)
    edition = canonical_edition(_field(body, "edition", 32))
    slug = _field(body, "slug", 48)
    if not edition or not slug:
        raise HTTPException(400, "An edition and an award slug are required.")
    match_key = _field(body, "match_key", 64)
    selected = _flag(body, "selected")
    if not stat_awards.award_type(slug):
        raise HTTPException(404, "No such award.")
    was = stat_awards.selection_state(edition, slug, match_key)
    db.execute_all([
        stat_awards.set_selected_stmt(edition, slug, match_key, selected, actor),
        admin_audit.stmt_request(request, "award_select",
                                 stat_awards.ref(edition, slug, match_key),
                                 int(was), int(selected)),
    ])
    return {"ok": True, "selected": selected}


@router.post("/api/awards/rename", name="api_award_rename")
async def api_award_rename(request: Request):
    """Retitle an award for good. The override lives on the award type, not the
    edition, so every future event inherits it — that is the whole point.
    Sending an empty title clears it back to the generated default."""
    actor = auth.require_admin(request)
    body = await _json_body(request)
    slug = _field(body, "slug", 48)
    if not slug:
        raise HTTPException(400, "An award slug is required.")
    t = stat_awards.award_type(slug)
    if not t:
        raise HTTPException(404, "No such award.")
    title = _field(body, "title", 96) or None
    sting = _field(body, "sting", 255) or None
    was = stat_awards.override_note(t["title"], t["sting"])  # captured before the write
    db.execute_all([
        stat_awards.rename_stmt(slug, title, sting, actor),
        admin_audit.stmt_request(request, "award_rename", slug, was,
                                 stat_awards.override_note(title, sting)),
    ])
    return {"ok": True, "slug": slug, "is_renamed": title is not None,
            "title": title or t["default_title"],
            "sting": sting or t["default_sting"]}


_CATEGORIES = {"event": "The event", "site": "This site",
               "next": "Next year", "other": "Something else"}
FEEDBACK_PER_HOUR = 5
_MIN_FILL_SECONDS = 3


def _feedback_message(su: dict, category: str, body: str) -> str:
    """No operator ping — feedback is read, not paged."""
    return "\n".join([
        f"\U0001f4dd **Feedback — {_CATEGORIES[category]}**",
        f"From: {notify.md(su['discord_name'] or 'unknown')} (discord {su['discord_id']})",
        f"When: {common.now_local()}",
        "",
        notify.md(body),
    ])


@router.post("/api/feedback", name="api_feedback")
async def api_feedback(request: Request):
    """Site feedback, attributed to the sender's Discord account.

    A tripped honeypot or an instantly-submitted form answers 200 and stores
    nothing — telling a bot which guard caught it only teaches it."""
    su = auth.session_user(request)
    if not su:
        raise HTTPException(403, "Sign in with Discord to send feedback.")
    form = await request.form()
    if (form.get("website") or "").strip():
        return {"ok": True}
    try:
        opened = int(form.get("started") or 0)
    except ValueError:
        opened = 0
    if opened < _MIN_FILL_SECONDS:
        return {"ok": True}
    body = (form.get("body") or "").strip()[:2000]
    if not body:
        raise HTTPException(400, "Nothing written.")
    category = form.get("category") if form.get("category") in _CATEGORIES else "other"
    recent = db.query_one(
        "SELECT COUNT(*) AS n FROM lan_feedback "
        "WHERE sent_by=%s AND created_at > NOW() - INTERVAL 1 HOUR",
        (su["discord_id"],),
    )
    if recent and recent["n"] >= FEEDBACK_PER_HOUR:
        raise HTTPException(429, "That's a few too many for one hour — try again later.")
    notified = await run_in_threadpool(
        notify.post_relay, settings.feedback_channel_id,
        _feedback_message(su, category, body), "",
    )
    db.execute(
        "INSERT INTO lan_feedback (category, body, sent_by, sent_name, sent_ip, notified) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (category, body, su["discord_id"], (su["discord_name"] or "")[:64] or None,
         common.client_ip(request), 1 if notified else 0),
    )
    return {"ok": True, "notified": notified}
