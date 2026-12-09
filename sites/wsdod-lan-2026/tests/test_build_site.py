"""The static build: one edition's header per page, a heading, and sign-in
links that come back to the page they were on.

Run: python -m pytest sites/wsdod-lan-2026/tests -q
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1]


def copy_lan_web_header(root):
    """The header and footer are lan-web's templates, with its shared sheet, script
    and font, read from the sibling app."""
    app = SITE.parent / "lan-web" / "app"
    dst = root.parent / "lan-web" / "app"
    shutil.copytree(app / "templates", dst / "templates", dirs_exist_ok=True)
    shutil.copytree(app / "static", dst / "static", dirs_exist_ok=True)


@pytest.fixture(scope="module")
def build_site():
    spec = importlib.util.spec_from_file_location("build_site", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    """A real build of the real prototype, into a copy so the checkout's dist/ is untouched."""
    root = tmp_path_factory.mktemp("site")
    for name in ("build_site.py", "design", "sponsors", "lan-stats", "assets"):
        src = SITE / name
        if src.is_dir():
            shutil.copytree(src, root / name)
        elif src.exists():
            shutil.copy2(src, root / name)
    copy_lan_web_header(root)
    subprocess.run([sys.executable, "-I", str(root / "build_site.py")], check=True,
                   capture_output=True, cwd=root)
    return root / "dist"


def test_other_editions_elements_are_dropped_with_their_children(build_site):
    html = ('<nav>\n  <a data-ed="a">A</a>\n  <a data-ed="b">B</a>\n'
            '  <div data-ed="b"><div>nested</div></div>\n  <a data-ed="a b">AB</a>\n'
            '  <img data-ed="b" src="x">\n</nav>\n')
    out = build_site.strip_other_editions(html, "a")
    assert out == '<nav>\n  <a data-ed="a">A</a>\n  <a data-ed="a b">AB</a>\n</nav>\n'


def test_an_unclosed_element_stops_the_build(build_site):
    with pytest.raises(SystemExit):
        build_site.strip_other_editions('<div data-ed="b"><div></div>', "a")


def test_a_data_edition_gets_its_name_as_the_heading(build_site):
    out = build_site.bake_hero_heading('<div id="ed-hero" hidden></div>',
                                       {"markup": False, "name": "Philly <2027>"})
    assert out == '<div id="ed-hero"><h1>Philly &lt;2027&gt;</h1></div>'
    same = '<div id="ed-hero" hidden></div>'
    assert build_site.bake_hero_heading(same, {"markup": True}) == same


PAGES = {"index.html": "/", "2026/index.html": "/2026/", "2025/index.html": "/2025/"}


def _header(page):
    start = page.index('<nav class="site-nav"')
    return page[start:page.index("</nav>", start)]


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_each_edition_page_has_one_heading_and_one_header(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    eid = re.search(r'<body[^>]*data-edition="([^"]+)"', page).group(1)
    assert page.count('<nav class="site-nav"') == 1
    assert "data-ed=" not in _header(page), "the header is the same on every edition"
    eds = re.findall(r'data-ed="([^"]+)"', page[page.index("</nav>"):])
    assert eds, "control: the page body carries edition-marked elements"
    assert all(eid in e.split() for e in eds), "another edition's element shipped"
    assert len(re.findall(r"<h1\b", page)) == 1
    assert '<a class="site-brand" href="/"' in _header(page)


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_header_sign_in_and_out_return_to_the_page(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    assert 'href="/login?next=%s"' % PAGES[rel] in page
    assert 'action="/logout?next=%s"' % PAGES[rel] in page


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_every_edition_uses_the_shared_labels_in_order(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    nav = page[page.index('<div class="site-links">'):page.index("</nav>")]
    items = re.findall(r'<summary[^>]*>([^<]+)</summary>|<a\b[^>]*href="([^"]+)"[^>]*>([^<]+)</a>', nav)
    assert [s or (h, t) for s, h, t in items] == [
        "Event", ("/venue", "Venue and travel"), ("/announcements", "News"), ("/free-agents", "Free agents"),
        ("/teams", "Teams"), ("/rules", "Rules"),
        "Archive", ("/", "Philly 2027"), ("/2026/", "Philly 2026"), ("/2025/", "Philly 2025"),
        ("/admin", "Staff"), ("/registration", "Register a team")]


@pytest.mark.parametrize("rel", ["2026/index.html", "2025/index.html"])
def test_an_archive_lists_its_landmarks_under_the_header(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    row = page[page.index('<nav class="onpage"'):]
    row = row[:row.index("</nav>")]
    assert re.findall(r'href="(#[^"]+)"', row)[0] in ("#event", "#ed-record")
    assert "<!--edition-status-->" not in page


def _edition_data(page, eid):
    block = re.search(r'<script id="editions" type="application/json">(.*?)</script>', page, re.S)
    return json.loads(block.group(1))["editions"][eid]


def test_home_leads_with_the_discord_and_points_at_last_year(dist):
    page = (dist / "index.html").read_text(encoding="utf-8")
    ed = _edition_data(page, "philly-2027")
    invites = set(re.findall(r'href="(https://discord\.gg/[^"]+)"', page))
    assert invites == {ed["discord"]}, "the button uses the invite the rest of the page links"
    assert ed["discord_cta"] == "Join the WSDoD Discord for announcements"
    assert ed["links"], "control: the hero still carries its other links"
    assert all(link.get("ghost") for link in ed["links"]), "the Discord button is the only primary one"
    assert ed["record"] == {"label": "See Philly 2026: results, stats, photos", "href": "/2026/"}
    assert (dist / "2026" / "index.html").exists()
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert "links.unshift({ label: ed.discord_cta, href: ed.discord })" in js
    assert 'el("p", "hero-record")' in js


def test_home_keeps_the_public_staff_block_as_one_line(dist):
    page = (dist / "index.html").read_text(encoding="utf-8")
    sec = re.search(r'<section id="staff-admin"[^>]*>(.*?)</section>', page, re.S).group(1)
    assert sec.count("<p") == 1 and 'id="staff-signin"' in sec and 'href="/admin"' in sec
    assert "staff-audit" not in page and "staff-caps" not in page


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_feedback_left_the_edition_pages_for_its_own_page(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    assert 'id="feedback"' not in page and 'href="#feedback"' not in page
    assert '<a href="/feedback">Feedback</a>' in page[page.index('<footer class="site-foot">'):]
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert 'location.hash === "#feedback"' in js and 'location.replace("/feedback")' in js
