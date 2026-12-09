"""How long a browser may keep a response: a versioned static asset for a year,
a signed-out event page for half a minute, and nothing that carries a session.

A route that sets its own Cache-Control keeps it; this only fills the gap."""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs

STATIC_DIR = Path(__file__).resolve().parent / "static"
SESSION_COOKIE = "session"

ASSET = b"public, max-age=31536000, immutable"
PAGE = b"public, max-age=30"
PRIVATE = b"private, no-store"

# Pages whose signed-out view is the same for everyone. Staff, captain and
# per-person pages are left out on purpose, whatever the cookie says.
PUBLIC_PAGES = re.compile(
    r"^/(?:announcements|awards|bracket|demos|gallery|lan|placements|rules|schedule"
    r"|seeds|stations|stats|teams|venue|watch|team/\d+|match/.+|\d{4}/.*)$")


@lru_cache(maxsize=None)
def asset_version(path: str) -> str | None:
    """A short content hash of a file under app/static, or None if there is none.
    Cached for the process: a deploy restarts it, and that is when files change."""
    f = (STATIC_DIR / path).resolve()
    if STATIC_DIR not in f.parents or not f.is_file():
        return None
    return hashlib.sha256(f.read_bytes()).hexdigest()[:12]


def _has_session(headers) -> bool:
    for k, v in headers:
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                if part.split("=", 1)[0].strip() == SESSION_COOKIE:
                    return True
    return False


def policy(method: str, path: str, query: str, status: int, has_session: bool,
           resp_headers: list[tuple[bytes, bytes]]) -> bytes | None:
    """The Cache-Control to add, or None to leave the response as it is."""
    names = {k.lower() for k, _ in resp_headers}
    if b"cache-control" in names:
        return None
    if path.startswith("/static/"):
        v = parse_qs(query).get("v", [""])[0]
        if status == 200 and v and v == asset_version(path[len("/static/"):]):
            return ASSET
        return None
    if has_session or b"set-cookie" in names:
        return PRIVATE
    ctype = next((v for k, v in resp_headers if k.lower() == b"content-type"), b"")
    if (method in ("GET", "HEAD") and status == 200 and ctype.startswith(b"text/html")
            and PUBLIC_PAGES.match(path)):
        return PAGE
    return None


class CacheControlMiddleware:
    """Outermost, so it sees the session cookie the session middleware sets."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        root = scope.get("root_path") or ""
        if root and path.startswith(root):
            path = path[len(root):] or "/"
        query = scope.get("query_string", b"").decode("latin-1")
        session = _has_session(scope.get("headers", []))

        async def send_with_policy(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                cc = policy(scope["method"], path, query, message["status"], session, headers)
                if cc is not None:
                    headers.append((b"cache-control", cc))
                    if cc == PAGE:
                        # A shared copy must never answer a request that carries a session.
                        headers.append((b"vary", b"Cookie"))
                    message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_policy)
