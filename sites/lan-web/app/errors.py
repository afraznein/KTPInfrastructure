"""Error responses a browser can read: the site shell for people, JSON for scripts."""
from __future__ import annotations

import logging
from urllib.parse import quote, urlsplit

from fastapi import Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, common

log = logging.getLogger(__name__)

_PAGES = {
    401: ("Sign in needed", "This page is for signed-in players. Sign in with Discord and you come straight back here."),
    403: ("Not allowed", "Your account cannot open this page."),
    404: ("Page not found", "There is nothing at this address. It may have moved, or the link may be wrong."),
    500: ("Something went wrong", "The page failed on our side. Try again in a minute; if it keeps happening, tell staff in the WSDoD Discord."),
}
STAFF_ONLY = "LAN staff only"
# What a refused form's page is called; the names the staff sidebar uses.
_FORM_PAGES = (
    ("/admin/registration", "Registration"), ("/admin/rosters", "Rosters"),
    ("/admin/staff-access", "Staff access"), ("/admin/audit-log", "Logs"),
    ("/admin/terms", "Edition and terms"), ("/admin/rules", "Rules text"),
    ("/admin/identity", "Player identity"), ("/admin/free-agents", "Free agents"),
    ("/admin/captain-dms", "Captain DMs"), ("/admin", "the run sheet"),
    ("/checkin", "Check-in"), ("/seeds", "Seeds"), ("/stations", "Servers"),
    ("/placements", "Placements"), ("/schedule", "Schedule"), ("/bracket", "Playoffs"),
    ("/veto", "the map veto"), ("/mapskip", "the map-skip poll"), ("/awards", "Awards"),
    ("/gallery", "Photos"), ("/announcements", "News"), ("/poll", "the seeding ballot"),
)
# A refusal raised before anything is written; a failure on our side may come after.
_UNCHANGED = (400, 404, 409, 413, 422, 429)


def _rel_path(request: Request) -> str:
    path, root = request.url.path, request.scope.get("root_path", "")
    return path[len(root):] if root and path.startswith(root) else path


def wants_html(request: Request) -> bool:
    """Only a browser asks for text/html; fetch(), curl and the API keep their JSON."""
    if _rel_path(request).startswith("/api/") or common.wants_json(request):
        return False
    return "text/html" in (request.headers.get("accept") or "")


def _signed_out(request: Request) -> bool:
    try:
        return not request.session.get(auth.SESSION_ID)
    except AssertionError:
        return True


def _form_page(request: Request) -> str:
    """The page a form was posted from, when the browser says and it is ours.
    The POST address itself would answer a sign-in return with 405."""
    ref = urlsplit(request.headers.get("referer") or "")
    if ref.netloc != request.url.netloc:
        return ""
    return common.safe_next(ref.path + (f"?{ref.query}" if ref.query else "")) or ""


def _form_page_name(path: str) -> str:
    path = urlsplit(path).path
    return next((name for start, name in _FORM_PAGES
                 if path == start or path.startswith(start + "/")), "the page you were on")


def _page(request: Request, status: int, heading: str, message: str, headers=None, here=None):
    from .templating import templates
    ctx = common.nav_ctx(request)
    if here is None:
        here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    ctx.update(status=status, heading=heading, message=message, here=here)
    back = _form_page(request) if request.method == "POST" and not _signed_out(request) else ""
    if back:
        ctx.update(back=back, back_name=_form_page_name(back), unchanged=status in _UNCHANGED)
    return templates.TemplateResponse(request, "error.html", ctx, status_code=status, headers=headers)


async def http_error(request: Request, exc: StarletteHTTPException):
    if not wants_html(request):
        return await http_exception_handler(request, exc)
    status = exc.status_code
    if status in (401, 403) and request.method in ("GET", "HEAD") and _signed_out(request):
        here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"{request.url_for('login')}?next={quote(here, safe='')}", status_code=303)
    if status in (401, 403) and _signed_out(request):
        # A form sent after the session lapsed: every guard reads that as "not on a
        # roster" or "not staff", which sends the player looking for the wrong fix.
        return _page(request, status, "Your sign-in expired",
                     "You were signed out before this form was sent, so nothing was saved. "
                     "Sign in again and you come back to the page; then send it once more.",
                     headers=getattr(exc, "headers", None), here=_form_page(request))
    heading, message = _PAGES.get(status, ("Request not completed", ""))
    if status == 403 and exc.detail == STAFF_ONLY:
        heading, message = "Staff only", "This page is for WSDoD staff. You are signed in, but not as staff."
    elif status == 401:
        heading, message = "Not on a roster", "You are signed in, but your Discord account is not on a team for this event yet."
    elif status not in _PAGES and isinstance(exc.detail, str):
        message = exc.detail
    elif status == 403 and isinstance(exc.detail, str):
        message = exc.detail
    return _page(request, status, heading, message, headers=getattr(exc, "headers", None))


async def server_error(request: Request, exc: Exception):
    if wants_html(request):
        try:
            return _page(request, 500, *_PAGES[500])
        except Exception:
            log.exception("error page failed to render")
            return PlainTextResponse("Internal Server Error", status_code=500)
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


def install(app) -> None:
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(Exception, server_error)
