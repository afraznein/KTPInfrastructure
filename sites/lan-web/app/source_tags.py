"""?src= marks a link the site posted somewhere, so the nightly traffic count can
tell where a visit came from. A tagged GET is answered with a redirect to the same
URL without the tag: nginx has already logged it, and a link copied from the
address bar afterwards carries no tag."""
from __future__ import annotations

from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

PARAM = "src"


def same_site_path(raw: str) -> str:
    """The request path as a same-site Location: '//host/x' would leave the site."""
    return "/" + quote(raw).lstrip("/")


def tagged(url: str, source: str) -> str:
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != PARAM]
    pairs.append((PARAM, source))
    return urlunsplit(parts._replace(query=urlencode(pairs)))


def untagged_location(path: str, query: str) -> str | None:
    """Where a tagged request goes, or None when it carries no tag."""
    if not query or PARAM + "=" not in query:
        return None
    pairs = parse_qsl(query, keep_blank_values=True)
    if not any(k == PARAM for k, _ in pairs):
        return None
    rest = [(k, v) for k, v in pairs if k != PARAM]
    return path + ("?" + urlencode(rest) if rest else "")


class SourceTagRedirectMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            query = scope.get("query_string", b"").decode("latin-1")
            target = untagged_location(same_site_path(scope["path"]), query)
            if target:
                await send({"type": "http.response.start", "status": 302,
                            "headers": [(b"location", target.encode("latin-1")),
                                        (b"content-length", b"0"),
                                        (b"cache-control", b"no-store")]})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)
