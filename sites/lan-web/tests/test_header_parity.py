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
SITE = Path(__file__).resolve().parents[2] / "wsdod"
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
                        dataclasses.replace(config.settings, registration_enabled=True,
                                            edition="philly-2027"))
    fake_db.add("FROM lan_settings", None)
    # Undrawn, as the static pages always are: the event pages join the Event menu
    # only on lan-web, once the schedule is drawn.
    fake_db.add("FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id", None)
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
            # "on" and "ed-here" mark where the visitor is, which differs by page.
            classes = " ".join(sorted(c for c in (a.get("class") or "").split()
                                      if c not in ("on", "ed-here")))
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
    return html[start:html.index("</nav>", start) + len("</nav>")]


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
    assert [r[4] for r in want if r[1] == "a"] == [
        "/", "/venue", "/announcements", "/free-agents", "/teams", "/rules", "/", "/2026/", "/2025/",
        "/registration", "/login"]
    assert shape(static) == want


def test_every_page_marks_its_own_edition(dist, lan_page):
    assert marked(lan_page()) == ["Rules"]
    assert 'class="ed-here" aria-current="true">Philly 2027<' in header(lan_page())
    home = (dist / "index.html").read_text(encoding="utf-8")
    assert marked(home) == ["Philly 2027"]
    assert '<a class="site-brand" href="/" aria-current="page">' in header(home)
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


def test_static_pages_load_lan_webs_shared_sheet_script_and_font_from_one_url(dist, client, lan_page):
    """The same URL on both halves, query included, so moving between them downloads
    the sheet, the script and the font once, and the static half gets the year-long cache."""
    def chrome(html):
        return sorted(re.sub(r"^https?://[^/]+", "", u) for u in
                      re.findall(r'(?:href|src)="([^"]*/static/chrome\.(?:css|js)[^"]*)"', html))
    want = chrome(lan_page())
    assert len(want) == 2 and all("?v=" in u for u in want), want
    for page in STATIC_PAGES.values():
        html = (dist / page).read_text(encoding="utf-8")
        assert chrome(html) == want, page
        assert 'href="/static/fonts/JetBrainsMono-Regular.woff2"' in html
        assert "assets/chrome." not in html and "assets/fonts/" not in html
    assert not (dist / "assets" / "chrome.css").exists()
    assert not (dist / "assets" / "fonts").exists()
    for url in want + ["/static/fonts/JetBrainsMono-Regular.woff2"]:
        r = client.get(url)
        name = url.split("?")[0][len("/static/"):]
        assert r.status_code == 200 and r.content == (APP / "static" / name).read_bytes(), url
    assert "immutable" in client.get(want[0]).headers.get("cache-control", "")


def test_static_pages_carry_lan_webs_footer(dist, lan_page):
    def foot(html):
        i = html.index('<footer class="site-foot">')
        return html[i:html.index("</footer>", i)]
    want = re.sub(r"http://testserver", "", foot(lan_page()))
    for page in STATIC_PAGES.values():
        assert foot((dist / page).read_text(encoding="utf-8")) == want, page


def test_the_font_is_self_hosted_with_its_licence():
    css = (APP / "static/chrome.css").read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\s*\{[^}]*\}", css)
    assert len(faces) == 2 and all('url("fonts/' in f for f in faces)
    assert "//" not in "".join(re.findall(r"url\(([^)]*)\)", css)), "no font from another origin"
    assert "SIL Open Font License" in (APP / "static/fonts/OFL.txt").read_text(encoding="utf-8")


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
    assert ">Schedule</a>" not in client.get("/rules").text
    assert 'class="site-nav"' in client.get("/rules").text


def test_event_row_shows_once_drawn(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    assert ">Schedule</a>" in header(client.get("/rules").text)


def test_footer_has_no_dead_support_link(dist, lan_page):
    for html in [lan_page()] + [(dist / p).read_text(encoding="utf-8") for p in STATIC_PAGES.values()]:
        assert "support.ktpdod.com" not in html
        assert '<a href="https://ktpleague.gg/">ktpleague.gg</a>' in html
