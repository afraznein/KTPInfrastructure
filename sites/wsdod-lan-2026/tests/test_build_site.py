"""The static build: one edition's header per page, a heading, and sign-in
links that come back to the page they were on.

Run: python -m pytest sites/wsdod-lan-2026/tests -q
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1]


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


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_each_edition_page_has_one_heading_and_one_editions_nav(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    eid = re.search(r'<body[^>]*data-edition="([^"]+)"', page).group(1)
    nav = page[page.index('<nav aria-label="Site">'):page.index("</nav>")]
    eds = re.findall(r'data-ed="([^"]+)"', nav)
    assert eds, "control: the nav carries edition-marked links"
    assert all(eid in e.split() for e in eds), "another edition's link shipped"
    assert len(re.findall(r"<h1\b", page)) == 1
    assert '<a class="brand" href="/">' in nav


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_header_sign_in_and_out_return_to_the_page(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    nxt = PAGES[rel].replace("/", "%2F")
    assert 'href="/login?next=%s"' % nxt in page
    assert 'action="/logout?next=%s"' % nxt in page


def test_the_upcoming_edition_uses_the_shared_labels_in_order(dist):
    page = (dist / "index.html").read_text(encoding="utf-8")
    nav = page[page.index('<div class="navlinks">'):page.index("</nav>")]
    links = re.findall(r'<a class="navlink[^"]*" href="([^"]+)"[^>]*>([^<]+)</a>', nav)
    assert links == [("/", "Home"), ("/registration", "Register"),
                     ("/free-agents", "Free agents"), ("/teams", "Teams"),
                     ("/announcements", "News"), ("/rules", "Rules"), ("/admin", "Staff")]
