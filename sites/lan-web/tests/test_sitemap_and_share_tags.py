"""A sitemap for search engines, and the share tags every lan-web page carries:
og:url plus the Twitter title, description and image the static pages have."""
import re
from dataclasses import replace

from app import common
from app.routes import public


def _locs(xml: str) -> list[str]:
    return re.findall(r"<loc>([^<]+)</loc>", xml)


def test_the_sitemap_lists_the_public_pages_and_not_the_private_ones(client):
    r = client.get("/sitemap.xml")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    assert r.text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    locs = _locs(r.text)
    for path in ("/teams", "/registration", "/free-agents", "/rules"):
        assert f"http://testserver{path}" in locs, path
    for path in ("/register", "/me", "/login", "/admin", "/admin/registration"):
        assert f"http://testserver{path}" not in locs, path
    assert len(locs) == len(set(locs))


def test_the_sitemap_takes_the_configured_host_not_the_request_one(client, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "settings", replace(config.settings, base_url="https://lan.example/"))
    locs = _locs(client.get("/sitemap.xml", headers={"host": "evil.example"}).text)
    assert locs and all(u.startswith("https://lan.example/") for u in locs)


def test_the_sitemap_adds_the_built_sites_indexable_pages(client, monkeypatch, tmp_path):
    (tmp_path / "2026").mkdir()
    (tmp_path / "hidden").mkdir()
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    (tmp_path / "2026" / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    (tmp_path / "hidden" / "index.html").write_text(
        '<html><head><meta name="robots" content="noindex"></head></html>', encoding="utf-8")
    monkeypatch.setattr(public, "settings", replace(public.settings, site_dir=str(tmp_path),
                                                    site_at_root=False, site_mount="/2026"))
    locs = _locs(client.get("/sitemap.xml").text)
    assert "http://testserver/2026/2026/" in locs and "http://testserver/2026/" in locs
    assert not any("hidden" in u for u in locs)


def test_a_page_carries_og_url_and_the_twitter_tags(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    html = client.get("/venue?utm=x").text
    head = html.split("</head>", 1)[0]
    assert '<meta property="og:url" content="http://testserver/venue">' in head
    for tag in ("twitter:title", "twitter:description", "twitter:image"):
        assert f'<meta name="{tag}" content="' in head, tag
    title = re.search(r'<meta property="og:title" content="([^"]*)"', head).group(1)
    assert f'<meta name="twitter:title" content="{title}">' in head


def test_page_url_drops_the_query_string():
    class Req:
        class url:
            scheme, netloc, path = "https", "dodworldseries.com", "/teams"
    assert common.page_url(Req) == "https://dodworldseries.com/teams"
