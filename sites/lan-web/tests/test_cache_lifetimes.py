"""Versioned static assets cache for a year, signed-out event pages briefly, and
nothing that carries a session is ever stored."""
import hashlib
import re

import pytest

from app import caching
from conftest import sign_in
from test_confirm_no_script_injection import _as_staff, fake  # noqa: F401

HTML = [(b"content-type", b"text/html; charset=utf-8")]


def _links(html: str) -> list[str]:
    return re.findall(r'(?:href|src)="([^"]*/static/[^"]+)"', html)


# ── versioned assets ─────────────────────────────────────────────────────
def test_a_page_links_its_assets_by_content_hash(client, fake):  # noqa: F811
    r = client.get("/watch")
    links = _links(r.text)
    assert any("/static/site.css?" in u for u in links)          # control: the probe finds the sheet
    for u in links:
        name = re.search(r"/static/([^?]+)", u).group(1)
        want = hashlib.sha256((caching.STATIC_DIR / name).read_bytes()).hexdigest()[:12]
        assert u.endswith(f"?v={want}"), u


def test_the_versioned_url_is_cached_for_a_year(client, fake):  # noqa: F811
    u = next(u for u in _links(client.get("/watch").text) if "site.css" in u)
    r = client.get(u)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("url", ["/static/site.css", "/static/site.css?v=0123456789ab"])
def test_an_unversioned_or_stale_asset_url_is_not_cached_long(client, url):
    # A stale hash would otherwise pin today's bytes under yesterday's name.
    r = client.get(url)
    assert r.status_code == 200
    assert "cache-control" not in r.headers


def test_a_path_outside_the_static_folder_has_no_version():
    assert caching.asset_version("../caching.py") is None
    assert caching.asset_version("site.css")                     # control


# ── pages ────────────────────────────────────────────────────────────────
def test_a_signed_out_event_page_is_cached_briefly_per_cookie(client, fake):  # noqa: F811
    r = client.get("/watch")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=30"
    assert "Cookie" in r.headers["vary"]
    assert "set-cookie" not in r.headers


def test_the_same_page_signed_in_is_never_stored(client, fake):  # noqa: F811
    sign_in(client, 4242)
    r = client.get("/watch")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, no-store"


def test_a_staff_page_is_never_stored(client, fake):  # noqa: F811
    _as_staff(client, fake)
    r = client.get("/admin")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, no-store"


def test_a_route_that_sets_its_own_header_keeps_it():
    own = HTML + [(b"Cache-Control", b"private, no-store")]
    assert caching.policy("GET", "/watch", "", 200, False, own) is None


@pytest.mark.parametrize("path", ["/admin", "/admin/registration", "/me", "/register",
                                  "/registration", "/checkin", "/free-agents/me", "/poll",
                                  "/invite/abc", "/login"])
def test_a_personal_or_staff_page_is_not_shared_even_signed_out(path):
    assert caching.policy("GET", path, "", 200, False, HTML) is None


def test_a_response_that_sets_a_cookie_is_never_stored():
    hdrs = HTML + [(b"set-cookie", b"session=x; path=/")]
    assert caching.policy("GET", "/schedule", "", 200, False, hdrs) == caching.PRIVATE


@pytest.mark.parametrize("path", ["/schedule", "/bracket", "/teams", "/team/7", "/2026/",
                                  "/2026/results/", "/match/some-slug/"])
def test_the_public_pages_are_shareable_signed_out(path):
    assert caching.policy("GET", path, "", 200, False, HTML) == caching.PAGE


@pytest.mark.parametrize("status,method,ctype", [(302, "GET", b"text/html"),
                                                 (404, "GET", b"text/html"),
                                                 (200, "POST", b"text/html"),
                                                 (200, "GET", b"text/calendar")])
def test_only_a_plain_html_answer_is_shared(status, method, ctype):
    hdrs = [(b"content-type", ctype)]
    assert caching.policy(method, "/schedule", "", status, False, hdrs) is None
