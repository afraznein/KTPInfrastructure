"""Public, no-auth pages."""
import functools
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import NoMatchFound

from .. import auth, bracket as bkt
from .. import common, db, demos, ics, match_reports, next_match, registration, roster_history, seeding
from .. import rules_text
from .. import terms as terms_mod
from .. import schedule as sched
from ..config import edition, settings
from ..templating import templates

router = APIRouter()

# Public HLTV relays (frp tunnel on the data server): server N relays on
# WATCH_BASE_PORT + N - 1. The names must match the hostnames the HUD overlay reports.
WATCH_HOST = "74.91.112.242"
WATCH_BASE_PORT = 28020
# The LAN box's servers, for an edition that has not recorded its own count.
DEFAULT_FEEDS = 5


def watch_feeds() -> list[dict]:
    """One field feed per game server of the running edition."""
    n = terms_mod.edition_record(settings.edition).server_count or DEFAULT_FEEDS
    return [{"server": i, "name": f"KTP LAN {i}", "connect": f"{WATCH_HOST}:{WATCH_BASE_PORT + i - 1}"}
            for i in range(1, n + 1)]


def _side(request: Request, team_id, name, score) -> dict:
    # A path, not a URL: the feed is cached across viewers, so no request's Host may ride in it.
    return {"name": name, "score": score,
            "url": request.url_for("team", team_id=team_id).path if team_id else None}


def live_matches(request: Request, is_admin: bool) -> dict[int, dict]:
    """Server number -> the match live on it, from the group schedule and the
    bracket, each only once staff have published it (staff see it before).
    rank orders them for the broadcast: group 0, placement 1, then each playoff
    round above the one before it."""
    out: dict[int, dict] = {}
    if seeding.reveal_schedule(is_admin, seeding.is_published("schedule_sat_published")):
        for m in sched.get_matches():
            if m["status"] == "live" and m["station"]:
                out[m["station"]] = {
                    "label": f"Round {m['round']}", "map": m.get("map"), "rank": 0,
                    "a": _side(request, m["team_a_id"], m["a_name"], m["score_a"]),
                    "b": _side(request, m["team_b_id"], m["b_name"], m["score_b"])}
    if seeding.reveal_schedule(is_admin, seeding.is_published("schedule_sun_published")):
        live = [r for r in bkt.get_bracket()
                if r["status"] == "live" and r["station"] and r["team_a_id"] and r["team_b_id"]]
        by = bkt.active_by_key() if live else {}
        upper = list(dict.fromkeys(m.get("stage") for m in by.values() if m.get("bracket") == "upper"))
        for r in live:
            meta = by.get(r["mkey"], {})
            stage = meta.get("stage")
            rank = 2 + upper.index(stage) if stage in upper else 1
            out[r["station"]] = {
                "label": meta.get("label", r["mkey"]), "map": r.get("map"), "rank": rank,
                "a": _side(request, r["team_a_id"], r["a_name"], r["score_a"]),
                "b": _side(request, r["team_b_id"], r["b_name"], r["score_b"])}
    return out


def featured_key() -> str:
    # The running edition's own row, so the next event starts with nothing pinned.
    return f"featured_server:{edition()}"


def pinned_server() -> int | None:
    try:
        raw = seeding.get_setting(featured_key())
    except Exception:
        return None
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def featured(matches: dict[int, dict], pinned: int | None) -> int | None:
    """The server whose match heads the broadcast: the one staff pinned while a
    match is live on it, else the furthest-along live playoff match, else the
    only live match. None when nothing says which one the stream carries."""
    if pinned in matches:
        return pinned
    if not matches:
        return None
    best = max(matches, key=lambda s: (matches[s].get("rank", 0), -s))
    if matches[best].get("rank", 0) > 0 or len(matches) == 1:
        return best
    return None


def latest_reports(request: Request, limit: int = 6) -> list[dict]:
    """This edition's newest match reports this viewer may see, newest first."""
    staff, published = match_reports.access(request)
    rows = [r for r in match_reports.listing(staff, published) if r["edition"] == settings.edition]
    return [{"url": request.url_for("match_report_box", match_key=r["match_key"]).path,
             "a": r["team_a"], "b": r["team_b"], "map": (r.get("map_name") or "").replace("dod_", "")}
            for r in reversed(rows[-limit:])]


@router.get("/health")
def health():
    """Green only when the database answers; names the newest applied migration
    so a deploy can see which schema it landed on."""
    try:
        row = db.query_one("SELECT MAX(filename) AS newest FROM lan_schema_migrations")
    except Exception:
        return JSONResponse({"status": "degraded", "db": "unreachable"}, status_code=503)
    return {"status": "ok", "db": "ok", "migration": (row or {}).get("newest")}


NO_DATES = "The event's dates are not set yet, so there is no calendar to add."


def _ics(text: str | None, filename: str) -> Response:
    if text is None:
        raise HTTPException(404, NO_DATES)
    return Response(
        content=text, media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/schedule.ics", name="schedule_ics")
def schedule_ics():
    return _ics(ics.schedule_feed(), f"wsdod-{edition()}.ics")


def _visible_team(request: Request, team_id: int) -> tuple[dict, bool]:
    """(team, pending) as the team page and its calendar may show it, or a 404.
    A registration awaiting approval is visible to its own players and staff only."""
    team = db.query_one("SELECT * FROM lan_teams WHERE id=%s AND edition=%s",
                        (team_id, settings.edition))
    pending = bool(team) and bool(team["registered_by"]) and not team["approved_at"]
    if pending:
        # The nav links every rostered player to their own team, approved or not.
        ident = auth.current_identity(request)
        if not (ident and ident["team_id"] == team_id) and not auth.is_admin(request):
            team = None
    if not team:
        raise HTTPException(404, "No such team.")
    return team, pending


@router.get("/team/{team_id}.ics", name="team_ics")
def team_ics(request: Request, team_id: int):
    team, _ = _visible_team(request, team_id)
    return _ics(ics.team_feed(team_id, team["name"]), f"wsdod-{edition()}-{team_id}.ics")


def get_rosters() -> list[dict]:
    """This edition's public teams with their rosters, ordered by seed then name.
    A registration still awaiting staff approval is left out."""
    return registration.public_teams()


# Keep the route NAME whatever the path is: base.html's nav and the post-OAuth
# redirect both resolve it via url_for("index"), so they follow this on their own.
@router.get("/lan" if settings.site_at_root else "/", name="index")
def index(request: Request):
    if settings.site_at_root:
        # The briefing template is Philly 2026's, and the front page carries the
        # running edition, so /lan hands over to it. Philly's record is at /2026/.
        return RedirectResponse(common.home_url(request), status_code=302)
    ctx = common.base_ctx(request, "briefing")
    try:
        ctx["team_count"] = db.query_one(
            f"SELECT COUNT(*) AS n FROM lan_teams WHERE {registration.PUBLIC_TEAMS}",
            (settings.edition,))["n"]
    except Exception:
        ctx["team_count"] = 0  # home stays up even if the DB is briefly down
    return templates.TemplateResponse(request, "index.html", ctx)


@router.get("/teams", name="teams")
def teams(request: Request):
    rosters = get_rosters()
    ctx = common.base_ctx(request, "teams")
    ctx["teams"] = rosters
    ctx["profile_urls"] = roster_history.profile_urls([t["id"] for t in rosters], settings.edition)
    # "N of cap" counts listed teams only; places left subtract every team that holds
    # a place, waiting ones included and sent-back ones not.
    ctx["waiting"] = registration.waiting_teams()
    ctx["listed"] = len(rosters)
    ctx["taken"] = registration.team_count()
    ctx["players"] = registration.seats()["taken"]
    ctx["reg_open"] = registration.is_open()
    return templates.TemplateResponse(request, "teams.html", ctx)


@router.get("/team/{team_id}", name="team")
def team_detail(request: Request, team_id: int):
    team, pending = _visible_team(request, team_id)
    players = db.query_all(
        "SELECT display_name, is_captain, is_sub, checked_in_at FROM lan_players WHERE team_id=%s "
        "ORDER BY is_captain DESC, is_sub, display_name",
        (team_id,),
    )
    saturday = sched.team_schedule(team_id)
    sunday = bkt.team_bracket(team_id)
    # Per-team match lists follow the same publish gate as the full schedule/
    # bracket pages: staff-only until an admin publishes. Hidden ones become a
    # "pending publish" note rather than exposing pairings.
    is_admin = auth.is_admin(request)
    sat_hidden = bool(saturday) and not seeding.reveal_schedule(
        is_admin, seeding.is_published("schedule_sat_published"))
    sun_hidden = bool(sunday) and not seeding.reveal_schedule(
        is_admin, seeding.is_published("schedule_sun_published"))
    if sat_hidden:
        saturday = []
    if sun_hidden:
        sunday = []
    ctx = common.base_ctx(request, "teams")
    ctx.update(
        team=team,
        pending=pending,
        players=players,
        short=registration.short_of(len(players)),
        # A team nobody has approved is not public, so it gets no public links.
        profile_urls={} if pending else roster_history.profile_urls([team_id], settings.edition),
        saturday=saturday,
        sunday=sunday,
        sat_hidden=sat_hidden,
        sun_hidden=sun_hidden,
        wins=sum(1 for m in saturday if m["result"] == "W"),
        losses=sum(1 for m in saturday if m["result"] == "L"),
        checkin_open=_safe(_checkin_open, False),
        reports=[] if pending else _safe(lambda: _team_reports(request, team["name"]), []),
        demo_count=0 if pending else _safe(lambda: len(demos.listing(team_id)), 0),
    )
    ident = ctx["ident"]
    ctx["my_captain"] = bool(ident and ident["team_id"] == team_id and ident["is_captain"])
    if ident and ident["team_id"] == team_id:
        ctx["next_match"] = next_match.for_ident(ident, is_admin, ctx["schedule_drawn"])
    return templates.TemplateResponse(request, "team.html", ctx)


def _safe(read, fallback):
    """Extras on the team page; none of them is a reason for the page to fail."""
    try:
        return read()
    except Exception:
        return fallback


def _checkin_open() -> bool:
    from .checkin_routes import is_open
    return is_open()


def _team_reports(request: Request, name: str) -> list[dict]:
    """This edition's match reports naming the team, as this viewer may see them."""
    staff, published = match_reports.access(request)
    return [r for r in match_reports.listing(staff, published)
            if r["edition"] == settings.edition and name in (r["team_a"], r["team_b"])]


@router.get("/feedback", name="feedback")
def feedback(request: Request):
    """The feedback form, on its own page: it posts to /api/feedback, which needs a Discord sign-in."""
    return templates.TemplateResponse(request, "feedback.html", common.base_ctx(request, "feedback"))


# The operator's ruling for Philly 2027; the edition record overrides either once staff set it.
VENUE_NAME = "TAP Esports Center (Chinatown)"
VENUE_ADDRESS = "924 Cherry St, Philadelphia, PA 19107"


@router.get("/venue", name="venue")
def venue(request: Request):
    """Venue and travel. Facts only: nothing here asks a visitor for anything."""
    ctx = common.base_ctx(request, "venue")
    try:
        ed = terms_mod.edition_record(settings.edition)
    except Exception:
        ed = terms_mod.Edition(key=settings.edition)
    ctx["venue_name"] = ed.venue_name or VENUE_NAME
    ctx["venue_address"] = ed.venue_address or VENUE_ADDRESS
    ctx["map_url"] = ("https://www.google.com/maps/search/?api=1&query="
                      + urllib.parse.quote_plus(ctx["venue_address"]))
    ctx["starts_on"], ctx["ends_on"] = ed.starts_on, ed.ends_on or ed.starts_on
    return templates.TemplateResponse(request, "venue.html", ctx)


@router.get("/rules", name="rules")
def rules(request: Request):
    ctx = common.base_ctx(request, "rules")
    ctx["fmt"] = bkt.format_facts()
    # The format follows from the field, so until the schedule is drawn the
    # public sees only what is settled.
    from .. import config
    ctx["rules_doc"] = rules_text.load(config.settings.edition)[0]
    try:
        ctx["rules_editor"] = bool(ctx.get("is_admin")) and auth.is_master_admin(request)
    except (TypeError, ValueError):
        ctx["rules_editor"] = False
    t = terms_mod.of(config.settings)
    try:
        ed = terms_mod.edition_record(config.settings.edition)
    except Exception:
        ed = terms_mod.Edition(key=config.settings.edition)
    ctx["known"] = {"team_cap": t.team_cap, "roster_max": t.roster_max,
                    "starts_on": ed.starts_on, "ends_on": ed.ends_on, "venue": ed.venue_name,
                    "maps": sched.map_pool()}
    return templates.TemplateResponse(request, "rules.html", ctx)


# Public pages worth a search result. The sign-up flow, /me and staff pages are left out.
SITEMAP_PAGES = ("teams", "registration", "free_agents", "rules", "venue", "announcements",
                 "schedule", "bracket", "watch", "awards", "gallery", "demos")
_NOINDEX = re.compile(r'<meta name="robots" content="[^"]*noindex', re.I)


@functools.lru_cache(maxsize=4)
def _static_pages(site_dir: str, prefix: str) -> tuple[str, ...]:
    """The built site's pages, read once: a rebuild needs a restart, as site_gate does."""
    if not site_dir:
        return ()
    root = Path(site_dir)
    out = []
    for p in sorted(root.rglob("index.html")):
        try:
            if _NOINDEX.search(p.read_text(encoding="utf-8")):
                continue
        except OSError:
            continue
        out.append(prefix + "/" + p.relative_to(root).as_posix()[: -len("index.html")])
    return tuple(out)


@router.get("/sitemap.xml", name="sitemap", include_in_schema=False)
def sitemap(request: Request):
    paths = ["/"]
    for name in SITEMAP_PAGES:
        try:
            paths.append(request.url_for(name).path)
        except NoMatchFound:
            continue
    prefix = "" if settings.site_at_root else settings.site_mount.rstrip("/")
    paths += _static_pages(settings.site_dir, prefix)
    base = common.public_base(request)
    urls = "".join(f"<url><loc>{xml_escape(base + p)}</loc></url>\n" for p in dict.fromkeys(paths))
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + "</urlset>\n")
    return Response(body, media_type="application/xml")


@router.get("/watch", name="watch")
def watch(request: Request):
    ctx = common.base_ctx(request, "watch")
    held = common.held_page(request, ctx, "Watch", "The broadcast")
    if held:
        return held
    try:
        ctx["twitch_channel"] = (seeding.get_setting("twitch_channel") or "").strip()
    except Exception:
        ctx["twitch_channel"] = ""
    live = live_matches(request, auth.is_admin(request))
    ctx["feeds"] = [{**f, "match": live.get(f["server"])} for f in watch_feeds()]
    ctx["featured_server"] = featured(live, pinned_server())
    ctx["featured"] = live.get(ctx["featured_server"])
    ctx["reports"] = _safe(lambda: latest_reports(request), [])
    return templates.TemplateResponse(request, "watch.html", ctx)


HUD_SERVERS_URL = "http://127.0.0.1:28080/api/servers"
HUD_TIMEOUT = 1.0
HUD_CACHE_SECONDS = 5.0
_hud_lock = threading.Lock()
_hud_cache: dict = {"until": 0.0, "live": {}, "feeds": [], "matches": {}, "featured": None}


def _fetch_hud_servers() -> dict[str, dict]:
    live: dict[str, dict] = {}
    try:
        with urllib.request.urlopen(HUD_SERVERS_URL, timeout=HUD_TIMEOUT) as r:
            for s in json.loads(r.read()).get("servers", []):
                if s.get("hostname"):
                    live[s["hostname"]] = s
    except Exception:
        pass
    return live


def _board(request: Request) -> dict:
    """The HUD status, the feed list and the live matches, read once per few
    seconds whoever is watching. The lock makes a stalled backend or database
    cost one thread, not one per open watch page. Public view only: staff
    preview unpublished matches on the page itself."""
    with _hud_lock:
        now = time.monotonic()
        if now >= _hud_cache["until"]:
            _hud_cache["live"] = _fetch_hud_servers()
            _hud_cache["feeds"] = watch_feeds()
            try:
                _hud_cache["matches"] = live_matches(request, False)
            except Exception:
                _hud_cache["matches"] = {}
            _hud_cache["featured"] = featured(_hud_cache["matches"], pinned_server())
            _hud_cache["until"] = time.monotonic() + HUD_CACHE_SECONDS
        return dict(_hud_cache)


@router.get("/watch/servers.json", name="watch_servers")
def watch_servers(request: Request):
    """Live field-feed status for the watch page: the HUD overlay backend through
    the local frp tunnel, offline-per-server when it does not answer, and the
    match live on each server from the schedule and bracket."""
    board = _board(request)
    live, matches = board["live"], board["matches"]
    servers = []
    for f in board["feeds"]:
        s = live.get(f["name"])
        servers.append({
            "server": f["server"],
            "name": f["name"],
            "connect": f["connect"],
            "online": bool(s.get("online")) if s else False,
            "players": int(s.get("players") or 0) if s else 0,
            "match": matches.get(f["server"]),
        })
    return {"servers": servers, "ok": bool(live), "featured": board.get("featured")}
