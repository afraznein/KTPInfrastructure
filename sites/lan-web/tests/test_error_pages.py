"""Browsers get error pages in the site shell; scripts and the API keep JSON."""
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import sign_in

HTML = {"accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


@pytest.fixture
def shell(fake_db):
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", None)
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    return fake_db


def _h1(html):
    return html.split("<h1", 1)[1].split(">", 1)[1].split("</h1>", 1)[0]


def test_a_browser_gets_a_404_page_in_the_shell(client, shell):
    r = client.get("/no-such-page", headers=HTML)
    assert r.status_code == 404 and r.headers["content-type"].startswith("text/html")
    assert _h1(r.text) == "Page not found"
    assert '<nav class="site-nav"' in r.text and '<footer class="site-foot">' in r.text
    assert "<title>Page not found · WSDoD</title>" in r.text


def test_scripts_and_the_api_keep_json(client, shell):
    assert client.get("/no-such-page").json() == {"detail": "Not Found"}
    assert client.get("/api/no-such-thing", headers=HTML).json() == {"detail": "Not Found"}
    r = client.get("/no-such-page", headers={"accept": "application/json, text/html"})
    assert r.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("path", ["/admin", "/admin/registration"])
def test_signed_out_staff_pages_go_to_sign_in_and_come_back(client, shell, path):
    r = client.get(path, headers=HTML, follow_redirects=False)
    assert r.status_code == 303
    loc = urlsplit(r.headers["location"])
    assert loc.path == "/login" and parse_qs(loc.query)["next"] == [path]


def test_a_signed_in_player_gets_a_friendly_staff_only_page(client, shell):
    sign_in(client, 7, "someone")
    r = client.get("/admin", headers=HTML, follow_redirects=False)
    assert r.status_code == 403 and _h1(r.text) == "Staff only"
    assert "You are signed in, but not as staff." in r.text
    assert "LAN staff only" not in r.text and '{"detail"' not in r.text


def test_the_staff_guard_still_answers_scripts_in_json(client, shell):
    r = client.get("/admin", follow_redirects=False)
    assert r.status_code == 403 and r.json() == {"detail": "LAN staff only"}


def test_a_form_post_without_html_accept_keeps_its_json(client, shell):
    r = client.post("/admin/terms/registration", data={}, follow_redirects=False)
    assert r.status_code == 403 and r.headers["content-type"] == "application/json"


@pytest.fixture
def boom():
    async def explode():
        raise RuntimeError("boom")
    app.add_api_route("/__test_boom", explode, methods=["GET"])
    app.add_api_route("/api/__test_boom", explode, methods=["GET"])
    yield TestClient(app, raise_server_exceptions=False)
    app.router.routes[:] = [r for r in app.router.routes if "__test_boom" not in getattr(r, "path", "")]


def test_a_crash_shows_a_500_page_to_a_browser(boom, shell):
    r = boom.get("/__test_boom", headers=HTML)
    assert r.status_code == 500 and _h1(r.text) == "Something went wrong"
    assert "RuntimeError" not in r.text and "Traceback" not in r.text


def test_a_crash_under_the_api_stays_json(boom, shell):
    r = boom.get("/api/__test_boom", headers=HTML)
    assert r.status_code == 500 and r.json() == {"detail": "Internal Server Error"}


def _signin_next(html):
    import html as _h
    import re
    body = html.split("Back to the home page", 1)[1]
    href = _h.unescape(re.search(r'href="([^"]*/login\?next=[^"]*)"', body).group(1))
    return parse_qs(urlsplit(href).query).get("next", [""])[0]


@pytest.mark.parametrize("path, form", [
    ("/register/rules", {"accept_rules": "1"}),
    ("/admin/team/add", {"name": "Team"}),
])
def test_a_form_sent_after_the_session_lapsed_says_so_and_returns_to_the_form(client, shell, path, form):
    r = client.post(path, data=form, follow_redirects=False,
                    headers={**HTML, "referer": "http://testserver/register?tab=roster"})
    assert r.status_code in (401, 403) and _h1(r.text) == "Your sign-in expired"
    assert "Not on a roster" not in r.text and "not as staff" not in r.text
    assert _signin_next(r.text) == "/register?tab=roster"


def test_a_lapsed_form_from_another_site_does_not_return_there(client, shell):
    r = client.post("/register/rules", data={}, follow_redirects=False,
                    headers={**HTML, "referer": "https://elsewhere.example/register"})
    assert _h1(r.text) == "Your sign-in expired" and _signin_next(r.text) == ""


def test_a_signed_in_player_off_every_roster_still_hears_that(client, shell):
    sign_in(client, 7, "someone")
    r = client.post("/register/rules", data={"accept_rules": "1"}, headers=HTML, follow_redirects=False)
    assert r.status_code == 403 and _h1(r.text) != "Your sign-in expired"
