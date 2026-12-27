"""Shared request and template-context helpers."""
from __future__ import annotations

import datetime
import logging
import zoneinfo

from fastapi import HTTPException, Request

from . import auth


log = logging.getLogger(__name__)

_EDT = datetime.timezone(datetime.timedelta(hours=-4), "EDT")


def event_tz(name: str | None = None) -> datetime.tzinfo:
    """The venue's zone: the edition record's, else LAN_TIMEZONE. Unset or
    unknown falls back to fixed UTC-4 rather than failing every page footer."""
    from . import config, terms
    if name is None:
        name = (terms.edition_record(config.settings.edition).timezone
                or getattr(config.settings, "timezone", ""))
    if not name:
        return _EDT
    try:
        return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        log.warning("LAN_TIMEZONE %r is not a known zone; using UTC-4", name)
        return _EDT


def now_local(now: datetime.datetime | None = None) -> str:
    """'02 DEC 2026 / 14:05 MST': the venue's wall clock with its abbreviation."""
    dt = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(event_tz())
    return dt.strftime("%d %b %Y / %H:%M ").upper() + (dt.tzname() or "").upper()


def client_ip(request: Request) -> str | None:
    """Real client IP from nginx (the app binds to 127.0.0.1, so
    request.client.host alone is useless). nginx sets X-Real-IP itself and
    appends to X-Forwarded-For, so only that header's LAST entry is its own."""
    v = (request.headers.get("x-real-ip") or "").strip()
    if v:
        return v[:45]
    v = request.headers.get("x-forwarded-for") or ""
    last = v.split(",")[-1].strip()
    if last:
        return last[:45]
    return request.client.host if request.client else None


def wants_json(request: Request) -> bool:
    """An ordinary form post gets its 303; a fetch() that asked for JSON gets JSON."""
    return "application/json" in (request.headers.get("accept") or "")


def safe_next(raw: str | None) -> str | None:
    """A caller-supplied return path, or None if it isn't plainly same-origin.

    Anything a browser could read as another origin — '//host', '/\\host', a
    scheme — is rejected outright rather than patched up."""
    v = (raw or "").strip()
    if not v.startswith("/") or v[1:2] in ("/", "\\"):
        return None
    if "://" in v or "\r" in v or "\n" in v:
        return None
    return v


def outbound_url(request, name: str, **params) -> str:
    """An absolute link for a Discord message. Built on LAN_WEB_BASE_URL when it
    is set to a real host, so a forged Host header cannot choose the domain;
    otherwise on the request, as before."""
    from urllib.parse import urlsplit
    path = request.url_for(name, **params).path
    from . import config
    base = (config.settings.base_url or "").rstrip("/")
    if urlsplit(base).hostname not in (None, "", "127.0.0.1", "localhost"):
        return base + path
    return str(request.url_for(name, **params))


def public_base(request) -> str:
    """The site's origin, no trailing slash, for links that leave the page: share
    tags and the sitemap. LAN_WEB_BASE_URL when it names a real host, so a forged
    Host header cannot choose it; otherwise the request's own."""
    from urllib.parse import urlsplit
    from . import config
    base = (config.settings.base_url or "").rstrip("/")
    if urlsplit(base).hostname not in (None, "", "127.0.0.1", "localhost"):
        return base
    return f"{request.url.scheme}://{request.url.netloc}"


def page_url(request) -> str:
    """This page's absolute address without its query string."""
    return public_base(request) + request.url.path


def discord_url(request, name: str, **params) -> str:
    """outbound_url tagged ?src=discord: Discord's app sends no referrer, so the
    tag is the only way the nightly traffic count can tell those visits apart."""
    from .source_tags import tagged
    return tagged(outbound_url(request, name, **params), "discord")


def home_url(request) -> str:
    """Where "home" is, for a post-logout style redirect.

    Not url_for("index"): that route is the LAN briefing, which moves to /lan
    once LAN_SITE_AT_ROOT is set — logging out would then land on the briefing
    rather than the front page. The site root is home in both modes."""
    return str(request.base_url)


def signed_in_id(request: Request) -> int | None:
    u = auth.session_user(request)
    return int(u["discord_id"]) if u else None


def need_signed_in_id(request: Request) -> int:
    me = signed_in_id(request)
    if me is None:
        raise HTTPException(401, "Sign in with Discord first.")
    return me


def clean_text(raw, limit: int) -> str:
    """Whitespace collapsed and cut to the column width."""
    return " ".join((raw or "").split())[:limit]


STAFF_RESULT = "staff_result"


def say(request: Request, text: str, ok: bool = True) -> None:
    """One result line for the next page staff see. It stays in view while the page
    is scrolled, so it reads the same wherever the redirect lands."""
    request.session[STAFF_RESULT] = {"text": text[:600], "ok": bool(ok)}


def done(request: Request, route: str, text: str, ok: bool = True, at: str = "", **params):
    """Back to one of this site's pages, at the block acted on, with a result line."""
    from fastapi.responses import RedirectResponse
    say(request, text, ok)
    url = str(request.url_for(route, **params))
    return RedirectResponse(f"{url}#{at}" if at else url, status_code=303)


def ask(text: str, yes: str, action: str, back: str, fields: dict) -> dict:
    """A question the page puts before a staff act that would lose something. The
    answer is the same form again with confirmed=1, so it needs no script."""
    kept = [(k, str(v)) for k, v in fields.items() if k != "confirmed" and isinstance(v, str)]
    return {"text": text, "yes": yes, "action": str(action), "back": str(back), "fields": kept}


def listed(things: list[str]) -> str:
    """'a', 'a and b', 'a, b and c'."""
    return " and ".join([", ".join(things[:-1])] * (len(things) > 1) + things[-1:])


def typed(value, limit: int = 8) -> str:
    """A refused field's raw text, cut short, to put back in the form it came from."""
    return str(value or "").strip()[:limit]


def registration_ctx(request: Request, **extra) -> dict:
    """Vars every registration and free-agent page needs."""
    from . import registration as reg
    ctx = base_ctx(request, "registration")
    ctx["reg"] = reg.status()
    ctx["steam_help"] = reg.STEAM_ID_HELP
    from . import steam_openid
    ctx["steam_proof"] = steam_openid.proven(request, signed_in_id(request))
    ctx["steam_error"] = bool(request.query_params.get("steam_error"))
    ctx["home"] = home_url(request)
    ctx.update(extra)
    return ctx


def base_ctx(request: Request, active: str = "") -> dict:
    """Vars every page needs. `request` is passed positionally to
    TemplateResponse, so it is intentionally NOT included here."""
    from . import event_field, seeding
    try:
        announcement = (seeding.get_setting("announcement") or "").strip()
    except Exception:
        announcement = ""  # never let a settings hiccup take the page down
    try:
        drawn = event_field.schedule_drawn()
    except Exception:
        drawn = False  # a hiccup hides the event pages rather than showing old results
    return {
        "active_page": active,
        # The site root, not url_for("index"): see home_url.
        "home": home_url(request),
        "session_user": auth.session_user(request),
        "ident": auth.current_identity(request),
        "is_admin": auth.is_admin(request),
        "staff_result": request.session.pop(STAFF_RESULT, None) if auth.is_admin(request) else None,
        "announcement": announcement,
        "schedule_drawn": drawn,
        "open_early": _open_early(drawn),
        "auto_refresh": None,  # live pages set seconds; suppressed for admins (mid-edit)
    }


def nav_ctx(request: Request, active: str = "") -> dict:
    """What the shared header needs, for pages that do not build base_ctx. Each
    read is guarded on its own: the header must never be why a page fails."""
    from . import event_field

    def safe(read, fallback):
        try:
            return read()
        except Exception:
            return fallback

    drawn = safe(event_field.schedule_drawn, False)
    return {
        "active_page": active,
        "home": home_url(request),
        "session_user": safe(lambda: auth.session_user(request), None),
        "ident": safe(lambda: auth.current_identity(request), None),
        "is_admin": safe(lambda: auth.is_admin(request), False),
        "schedule_drawn": drawn,
        "open_early": _open_early(drawn),
    }


def open_before_draw() -> list[tuple[str, str, str]]:
    """Event pages staff have opened ahead of the draw, as (route, label, key) for
    the header: the two captains' votes, and the check-in desk."""
    from . import mapskip, seeding
    from .routes import checkin_routes
    return ([("seeds", "Seeding", "seeds")] if seeding.poll_is_open() else []) \
        + ([("mapskip", "Map-skip vote", "mapskip")] if mapskip.poll_is_open() else []) \
        + ([("checkin", "Check-in", "checkin")] if checkin_routes.is_open() else [])


def _open_early(drawn: bool) -> list:
    if drawn:
        return []  # the header lists every event page once drawn
    try:
        return open_before_draw()
    except Exception:
        return []


VOTE_NOT_OPEN = "Captains vote here before the draw, once staff open the poll. Nothing to show until then."


def held_page(request: Request, ctx: dict, title: str, what: str, tab: str | None = None,
              note: str = ""):
    """The placeholder an event-weekend page shows the public while the running
    edition has no schedule, or None to render the page as usual.

    Those pages read tables with no edition, so until a schedule is drawn
    everything on them is an earlier event's. Staff still get the page, to run it."""
    if ctx["schedule_drawn"]:
        return None
    if ctx["is_admin"]:
        ctx["held_for_public"] = True
        return None
    from .templating import templates
    ctx.update(held_title=title, held_what=what, held_tab=tab, held_note=note)
    return templates.TemplateResponse(request, "held.html", ctx)


def require_running_edition(raw: str | None) -> None:
    """Uploads file into the running edition only. A form that names another (a
    past edition's archive page) is refused rather than filed under the wrong event;
    a form that names none is the running edition's own page."""
    from . import config
    try:
        asked = config.asked_edition(raw)
    except ValueError:
        raise HTTPException(400, "That is not an edition.")
    if asked != config.edition():
        raise HTTPException(409, "That edition is finished, so it takes no more uploads. "
                                 "Photos and demos go to the current event's pages.")
