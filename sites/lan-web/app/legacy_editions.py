"""A GET or HEAD whose ?edition= names a retired key gets a 301 to the same URL
with the current key, so old links and cached pages stop showing it. Readers map
the key too (config.canonical_edition), so a POST that names it still works."""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode

from .config import LEGACY_EDITIONS
from .source_tags import same_site_path


def legacy_location(path: str, query: str) -> str | None:
    """The URL to send this request to, or None when it names no retired key."""
    if not query or "edition=" not in query:
        return None
    pairs = parse_qsl(query, keep_blank_values=True)
    if not any(k == "edition" and v.strip() in LEGACY_EDITIONS for k, v in pairs):
        return None
    fixed = [(k, LEGACY_EDITIONS.get(v.strip(), v) if k == "edition" else v) for k, v in pairs]
    return f"{path}?{urlencode(fixed)}"


class LegacyEditionRedirectMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            query = scope.get("query_string", b"").decode("latin-1")
            path = same_site_path(scope["path"])
            target = legacy_location(path, query)
            if target:
                await send({"type": "http.response.start", "status": 301,
                            "headers": [(b"location", target.encode("latin-1")),
                                        (b"content-length", b"0"),
                                        (b"cache-control", b"public, max-age=86400")]})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)
