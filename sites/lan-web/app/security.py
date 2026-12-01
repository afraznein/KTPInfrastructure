"""Response headers: the page policy on rendered pages, nosniff on everything."""
from __future__ import annotations

import secrets

TWITCH_SCRIPT = "https://embed.twitch.tv"
TWITCH_FRAMES = "https://embed.twitch.tv https://player.twitch.tv"


def nonce(request) -> str:
    """One per request, shared by every inline script the page renders."""
    n = getattr(request.state, "csp_nonce", None)
    if n is None:
        n = request.state.csp_nonce = secrets.token_urlsafe(18)
    return n


def page_policy(n: str) -> str:
    # Inline style attributes are everywhere in the templates, so styles stay
    # permissive; scripts are what an injected name could run.
    return "; ".join([
        "default-src 'self'",
        f"script-src 'self' 'nonce-{n}' {TWITCH_SCRIPT}",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        f"frame-src {TWITCH_FRAMES}",
        "object-src 'none'",
        "base-uri 'none'",
        "frame-ancestors 'none'",
    ])


def apply_page_headers(request, response) -> None:
    response.headers["Content-Security-Policy"] = page_policy(nonce(request))
    response.headers["X-Frame-Options"] = "DENY"


class NoSniffMiddleware:
    """Uploads are served by extension; never let a browser second-guess the type."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() != b"x-content-type-options"]
                headers.append((b"x-content-type-options", b"nosniff"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_header)
