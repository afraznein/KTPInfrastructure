"""The static build's <head>: icons and the share card ship in dist/ and every
page links them by a path that resolves from where it sits.

Run: python -m pytest sites/wsdod-lan-2026/tests -q
"""
import posixpath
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
def dist(tmp_path_factory):
    """A real build into a copy, so the checkout's dist/ is untouched."""
    root = tmp_path_factory.mktemp("site")
    for name in ("build_site.py", "design", "sponsors", "lan-stats", "static"):
        src = SITE / name
        if src.is_dir():
            shutil.copytree(src, root / name)
    shutil.copy2(SITE / "build_site.py", root / "build_site.py")
    copy_lan_web_header(root)
    subprocess.run([sys.executable, "-I", str(root / "build_site.py")], check=True,
                   capture_output=True, cwd=root)
    return root / "dist"


def test_the_icon_and_share_card_ship(dist):
    assert (dist / "favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
    png = (dist / "assets" / "share.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(png[16:20], "big") == 1200 and int.from_bytes(png[20:24], "big") == 630
    assert (dist / "assets" / "icon.svg").read_text(encoding="utf-8").startswith("<svg")


def _pages(dist):
    return [p for p in dist.rglob("index.html")]


def test_every_page_links_icons_that_exist(dist):
    pages = _pages(dist)
    assert len(pages) > 3, "control: the build wrote the edition and match pages"
    for page in pages:
        html = page.read_text(encoding="utf-8")
        head = html[:html.index("</head>")]
        hrefs = re.findall(r'<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"', head)
        assert len(hrefs) == 3, page
        here = page.parent.relative_to(dist).as_posix()
        for href in hrefs:
            target = posixpath.normpath(posixpath.join(here, href))
            assert (dist / target).is_file(), (page, href)
        assert 'property="og:image" content="https://dodworldseries.com/assets/share.png"' in head
        assert 'name="twitter:card" content="summary_large_image"' in head


@pytest.mark.parametrize("rel,title", [
    ("index.html", "World Series of Day of Defeat · Philly 2027 · WSDoD"),
    ("2026/index.html", "Results and stats · Philly 2026 · WSDoD"),
    ("2025/index.html", "Results · Philly 2025 · WSDoD"),
])
def test_edition_titles_follow_the_shared_pattern(dist, rel, title):
    html = (dist / rel).read_text(encoding="utf-8")
    assert "<title>%s</title>" % title in html
    assert re.search(r'<meta name="description" content="[^"]{40,}">', html)


def test_a_static_file_may_not_replace_a_built_one(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_site", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / "static" / "assets").mkdir(parents=True)
    (tmp_path / "static" / "assets" / "site.css").write_text("x")
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "assets" / "site.css").write_text("built")
    mod.STATIC_DIR = str(tmp_path / "static")
    with pytest.raises(SystemExit):
        mod.copy_static(str(tmp_path / "dist"))


def test_robots_txt_ships_and_keeps_crawlers_off_staff_and_sign_in_paths(dist):
    robots = (dist / "robots.txt").read_text(encoding="utf-8")
    assert robots.startswith("User-agent: *\n") and "\r" not in robots
    rules = [line.split(":", 1)[1].strip() for line in robots.splitlines() if line.startswith("Disallow:")]
    assert {"/admin", "/api/", "/invite/", "/login"} <= set(rules)
    assert "/" not in rules and "" not in rules
    assert "Sitemap: https://dodworldseries.com/sitemap.xml" in robots.splitlines()


def test_the_register_link_needs_no_script_and_no_page_carries_a_noscript(dist):
    home = (dist / "index.html").read_text(encoding="utf-8")
    bare = re.sub(r"<script\b.*?</script>", "", home, flags=re.S)
    main = bare[bare.index("<main"):bare.index("</main>")]
    assert 'href="/registration">Register a team</a>' in main
    assert "<noscript" not in home
    for archive in ("2026", "2025"):
        assert "<noscript" not in (dist / archive / "index.html").read_text(encoding="utf-8")


def test_award_result_tables_do_not_push_a_phone_page_sideways(dist):
    css = (dist / "assets" / "site.css").read_text(encoding="utf-8")
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert re.search(r"\.logtable\.fit \{ min-width: 0; \}", css)
    assert 'WS.el("table", "logtable fit")' in js
    assert 'var body = WS.el("div", "body scrollbox");' in js
