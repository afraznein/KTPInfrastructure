"""One header for the whole site: the static edition pages carry exactly the
header lan-web renders, so crossing between them moves nothing (U2-01)."""
import dataclasses
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app import config

APP = Path(__file__).resolve().parents[1] / "app"
SITE = Path(__file__).resolve().parents[2] / "wsdod-lan-2026"
STATIC_PAGES = {"philly-2027": "index.html", "philly-2026": "2026/index.html",
                "philly-2025": "2025/index.html"}
VOID = {"img", "br", "hr", "input", "meta", "link", "source"}


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("build_site_parity", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.DIST = str(tmp_path_factory.mktemp("site") / "dist")
    assert mod.main() == 0
    return Path(mod.DIST)


@pytest.fixture
def lan_page(client, fake_db, monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, registration_enabled=True))
    fake_db.add("FROM lan_settings", None)
    return lambda path="/rules": client.get(path).text


class _Shape(HTMLParser):
    """The header as (depth, tag, classes, id, href, text) rows. Hidden subtrees
    are what the visitor does not see, so they drop unless keep_hidden."""

    def __init__(self, keep_hidden=False):
        super().__init__()
        self.rows, self.stack, self.hidden_at, self.keep_hidden = [], [], None, keep_hidden

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in VOID:
            return
        self.stack.append(tag)
        if self.hidden_at is None and "hidden" in a and not self.keep_hidden:
            self.hidden_at = len(self.stack)
        if self.hidden_at is None:
            href = re.sub(r"^http://testserver", "", a.get("href") or "").split("?")[0]
            classes = " ".join(sorted(c for c in (a.get("class") or "").split() if c != "on"))
            self.rows.append([len(self.stack), tag, classes, a.get("id"), href, ""])

    def handle_endtag(self, tag):
        if tag in VOID or not self.stack:
            return
        if self.hidden_at == len(self.stack):
            self.hidden_at = None
        self.stack.pop()

    def handle_data(self, data):
        if self.hidden_at is None and self.rows and data.strip():
            self.rows[-1][5] += " ".join(data.split())


def header(html):
    start = html.index('<nav class="site-nav"')
    ed = html.index('<nav class="site-editions"', start)
    return html[start:html.index("</nav>", ed) + len("</nav>")]


def shape(html, keep_hidden=False):
    p = _Shape(keep_hidden)
    p.feed(header(html))
    return [tuple(r) for r in p.rows]


def marked(html):
    """The labels of the header's current-page marks."""
    return re.findall(r'aria-current="page"[^>]*>([^<]+)<', header(html))


@pytest.mark.parametrize("eid", list(STATIC_PAGES))
def test_static_page_header_is_lan_webs(dist, lan_page, eid):
    static = (dist / STATIC_PAGES[eid]).read_text(encoding="utf-8")
    want = shape(lan_page())
    assert [r[4] for r in want if r[1] == "a"][:8] == [
        "/", "/", "/registration", "/free-agents", "/teams", "/announcements", "/rules", "/login"]
    assert shape(static) == want


def test_every_page_marks_its_own_edition(dist, lan_page):
    assert marked(lan_page()) == ["Rules", "Philly 2027"]
    assert marked((dist / "index.html").read_text(encoding="utf-8")) == ["Home", "Philly 2027"]
    assert marked((dist / "2026/index.html").read_text(encoding="utf-8")) == ["Philly 2026"]
    assert marked((dist / "2025/index.html").read_text(encoding="utf-8")) == ["Philly 2025"]


def test_static_signed_in_pill_is_built_like_lan_webs(dist, client, fake_db, monkeypatch):
    from app import auth
    from conftest import sign_in
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", {"player_id": 1, "discord_id": 5, "discord_name": "nein",
                                       "display_name": "nein", "steam_id": None, "is_captain": 1,
                                       "team_id": 3, "team_name": "PIR", "registered_by": None,
                                       "approved_at": None})
    sign_in(client, 5, "nein")

    def pill(html, keep_hidden):
        rows = shape(html, keep_hidden)
        i = next(n for n, r in enumerate(rows) if r[3] == "nav-signedin")
        out = [rows[i]]
        for r in rows[i + 1:]:
            if r[0] <= rows[i][0]:
                break
            out.append(r)
        return [r[:4] for r in out]

    static = (dist / "2026/index.html").read_text(encoding="utf-8")
    assert pill(static, True) == pill(client.get("/rules").text, False)


def test_static_pages_load_lan_webs_header_sheet(dist):
    assert (dist / "assets/chrome.css").read_bytes() == (APP / "static/chrome.css").read_bytes()
    for page in STATIC_PAGES.values():
        assert 'assets/chrome.css">' in (dist / page).read_text(encoding="utf-8")


def test_header_sheet_holds_the_layout_still():
    css = (APP / "static/chrome.css").read_text(encoding="utf-8")
    assert re.search(r"html\s*\{\s*scrollbar-gutter:\s*stable", css)
    signout = re.search(r"\.site-nav \.signout button[^{]*\{([^}]*)\}", css).group(1)
    assert "letter-spacing: inherit" in signout


def test_no_support_pill_in_the_header_and_the_footer_keeps_it(dist):
    for page in STATIC_PAGES.values():
        html = (dist / page).read_text(encoding="utf-8")
        assert "Support KTP" not in header(html)
        assert "github.com/sponsors/afraznein" in html[html.index("<footer"):]


def test_event_row_waits_for_the_draw_even_for_staff(client, fake_db, monkeypatch):
    from app import auth
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id", None)
    assert 'class="site-event"' not in client.get("/rules").text
    assert 'class="site-nav"' in client.get("/rules").text


def test_event_row_shows_once_drawn(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    assert 'class="site-event"' in client.get("/rules").text


def test_footer_has_no_dead_support_link(dist, lan_page):
    for html in [lan_page()] + [(dist / p).read_text(encoding="utf-8") for p in STATIC_PAGES.values()]:
        assert "support.ktpdod.com" not in html
        assert '<a href="https://ktpleague.gg/">KTP — Keep the Practice</a>' in html
