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


TABS = {"2026": ["results", "bracket", "stats", "teams", "awards", "photos", "rules"],
        "2025": ["bracket", "teams", "stats"]}
PAGES = {"index.html": "/", "2026/index.html": "/2026/", "2025/index.html": "/2025/"}
PAGES.update({"%s/%s/index.html" % (y, tab): "/%s/%s/" % (y, tab)
              for y, tabs in TABS.items() for tab in tabs})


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
        "Event", ("/announcements", "News"), ("/free-agents", "Free agents"),
        ("/teams", "Teams"), ("/rules", "Rules"),
        "Archive", ("/", "Philly 2027"), ("/2026/", "Philly 2026"), ("/2025/", "Philly 2025"),
        ("/admin", "Staff"), ("/registration", "Register a team")]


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


def test_the_edition_filter_is_exercised(dist):
    """Control for the heading test: some page of each archive still carries
    edition-marked elements, so 'no other edition's element' is not vacuous."""
    for year in TABS:
        pages = [(dist / year / "index.html")] + [dist / year / t / "index.html" for t in TABS[year]]
        assert any('data-ed="' in p.read_text(encoding="utf-8") for p in pages), year


# The single archive page's in-page anchors, as the "On this page" row and the
# 2025 edition module named them before the split.
OLD_ANCHORS = {
    "2026": {"event": "", "teams": "teams", "results": "results", "stats": "stats",
             "awards": "awards", "rules": "rules", "archive": "photos", "staff-sec": ""},
    "2025": {"ed-record": "", "ed-results": "", "ed-purse": "", "ed-credits": "",
             "ed-teams": "teams", "ed-bracket": "bracket", "stats-25": "stats"},
}


def _forward_map(page):
    m = re.search(r"var m = (\{.*?\}), h = location\.hash", page)
    assert m, "the overview carries the old-anchor forwarder"
    return json.loads(m.group(1))


@pytest.mark.parametrize("year", sorted(OLD_ANCHORS))
def test_every_old_anchor_still_lands(dist, year):
    page = (dist / year / "index.html").read_text(encoding="utf-8")
    fwd = _forward_map(page)
    assert len(fwd) > len([t for t in OLD_ANCHORS[year].values() if t]), "control: inner ids forward too"
    for anchor, tab in OLD_ANCHORS[year].items():
        if not tab:
            assert 'id="%s"' % anchor in page and anchor not in fwd, anchor
            continue
        assert fwd[anchor] == [tab + "/", False], anchor
        assert 'id="%s"' % anchor in (dist / year / tab / "index.html").read_text(encoding="utf-8")
    for anchor, (to, keep) in fwd.items():
        assert 'id="%s"' % anchor not in page, "forwarding an id the overview still holds"
        assert 'id="%s"' % anchor in (dist / year / to / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("year", sorted(TABS))
def test_each_archive_page_has_the_tab_row_with_itself_current(dist, year):
    for tab in [""] + TABS[year]:
        path = dist / year / tab / "index.html" if tab else dist / year / "index.html"
        page = path.read_text(encoding="utf-8")
        row = re.search(r'<nav class="arc-tabs"[^>]*>(.*?)</nav>', page).group(1)
        links = re.findall(r'<a href="([^"]+)"([^>]*)>', row)
        assert len(links) == len(TABS[year]) + 1
        current = [h for h, attrs in links if 'aria-current="page"' in attrs]
        assert current == (["../%s/" % tab] if tab else ["./"])
        for href, _attrs in links:
            assert (path.parent / href / "index.html").resolve().exists(), (path, href)
        assert 'class="onpage' not in page


def test_2026_overview_leads_with_the_champion_and_is_light(dist):
    page = (dist / "2026" / "index.html").read_text(encoding="utf-8")
    assert len(page.encode("utf-8")) < 60 * 1024
    after = page[page.index("<h1"):]
    after = after[:after.index("</p>")]
    assert "North Atlantic Treaty Org" in after
    blocks = re.findall(r'<script id="([^"]+)" type="application/json">', page)
    assert blocks == ["editions"], "the stats data ships on the Stats page only"
    stats = (dist / "2026" / "stats" / "index.html").read_text(encoding="utf-8")
    assert 'id="lan-data"' in stats and 'id="lanboard-data"' in stats
    for tab in TABS["2026"]:
        if tab != "stats":
            other = (dist / "2026" / tab / "index.html").read_text(encoding="utf-8")
            assert 'id="lan-data"' not in other and 'id="lanboard-data"' not in other, tab


def test_2026_pages_use_the_site_s_words(dist):
    pages = list((dist / "2026").rglob("*.html"))
    assert len(pages) > 100, "control: the match pages are in the sweep"
    for p in pages:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"compan", text, re.I), p
        assert "order of battle" not in text and "LAN command" not in text, p


def test_2025_is_philly_2025_with_one_short_note(dist):
    pages = [dist / "2025" / "index.html"] + [dist / "2025" / t / "index.html" for t in TABS["2025"]]
    first = pages[0].read_text(encoding="utf-8")
    assert re.search(r"<h1[^>]*>([^<]*)</h1>", first).group(1) == "Philly 2025"
    after = first[first.index("</h1>"):]
    assert "G.SKILL" in after[:after.index('<ol class="arc-line"')]
    for p in pages:
        text = p.read_text(encoding="utf-8")
        assert "DoD LAN 2025" not in text
        assert text.count("note-box") <= 1, p
    stats = (dist / "2025" / "stats" / "index.html").read_text(encoding="utf-8")
    assert "How these numbers were made" in stats and "Jane" in stats
    # The edition module leaves a built page alone; the record is in the markup.
    assert _edition_data(first, "philly-2025")["markup"] is True
    assert "teams" not in _edition_data(first, "philly-2025")
    assert (dist / "2025" / "teams" / "index.html").read_text(encoding="utf-8").count("teamcard") >= 12


def test_every_match_address_still_answers(dist):
    slugs = json.loads((SITE / "lan-stats" / "match-slugs.json").read_text(encoding="utf-8"))
    assert slugs, "control: there are matches to check"
    for mid, slug in slugs.items():
        page = (dist / "2026" / "match" / slug / "index.html").read_text(encoding="utf-8")
        assert 'href="../../results/"' in page and "#results" not in page
        for old in ("2026/match/%s" % mid, "match/%s" % slug, "match/%s" % mid):
            assert (dist / old / "index.html").exists(), old
    results = (dist / "2026" / "results" / "index.html").read_text(encoding="utf-8")
    linked = set(re.findall(r'<a href="\.\./match/([^/"]+)/">', results))
    assert linked == set(slugs.values()), "the match log links every match page from its new home"
