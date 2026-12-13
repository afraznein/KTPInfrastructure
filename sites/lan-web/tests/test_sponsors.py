"""The sponsor strip, on both sites: present with a list, absent without one.

The logo here is a placeholder drawn for the test, not anyone's mark."""
import dataclasses
from types import SimpleNamespace
import importlib.util
import json
from pathlib import Path

import pytest

from app import config, sponsors
from app.templating import templates

SITE = Path(__file__).resolve().parents[2] / "wsdod"
PLACEHOLDER_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40">'
                   b'<rect width="120" height="40"/></svg>')
FOOTER_PAGE = "<main>body</main>\n  <footer class=\"split\"><p>x</p></footer>\n"


@pytest.fixture(scope="module")
def build_site():
    spec = importlib.util.spec_from_file_location("build_site", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sponsor_dir(tmp_path, entries, logo=True):
    d = tmp_path / "sponsors"
    (d / "logos").mkdir(parents=True)
    if logo:
        (d / "logos" / "placeholder.svg").write_bytes(PLACEHOLDER_SVG)
    (d / "test-ed.json").write_text(json.dumps(entries), encoding="utf-8")
    return str(d)


SAMPLE = [
    {"name": "Placeholder Co", "link": "https://example.com/", "logo": "placeholder.svg",
     "width": 120, "height": 40, "tier": "Gold"},
    {"name": "A Person"},
]


def test_an_empty_list_leaves_the_page_byte_identical(build_site, tmp_path):
    lst = build_site.load_sponsors("test-ed", _sponsor_dir(tmp_path, []))
    assert lst == []
    assert build_site.add_sponsors(FOOTER_PAGE, lst) == FOOTER_PAGE


def test_a_sample_list_renders_the_strip_and_the_backed_by_section(build_site, tmp_path):
    lst = build_site.load_sponsors("test-ed", _sponsor_dir(tmp_path, SAMPLE))
    out = build_site.add_sponsors(FOOTER_PAGE, lst)
    assert out != FOOTER_PAGE
    strip = out[out.index('<ul class="sponsor-strip"'):out.index("</footer>")]
    assert 'href="https://example.com/"' in strip and 'aria-label="Placeholder Co"' in strip
    assert "mask-image:url(data:image/svg+xml;base64," in strip
    assert "aspect-ratio:120/40" in strip
    assert "A Person" not in strip, "a sponsor without a logo has nothing to show in the strip"
    section = out[out.index('<section id="backed-by"'):out.index("<footer")]
    assert "Placeholder Co" in section and "A Person" in section and "Gold" in section


def test_a_match_page_gets_the_strip_but_not_the_section(build_site, tmp_path):
    lst = build_site.load_sponsors("test-ed", _sponsor_dir(tmp_path, SAMPLE))
    out = build_site.add_sponsors(FOOTER_PAGE, lst, home=False)
    assert 'class="sponsor-strip"' in out and "backed-by" not in out


def test_people_without_logos_show_in_the_section_only(build_site, tmp_path):
    lst = build_site.load_sponsors("test-ed", _sponsor_dir(tmp_path, [{"name": "A Person"}]))
    out = build_site.add_sponsors(FOOTER_PAGE, lst)
    assert "sponsor-strip" not in out and '<section id="backed-by"' in out


@pytest.mark.parametrize("entries", [
    [{"name": "X", "link": "http://example.com/"}],
    [{"name": "X", "url": "https://example.com/"}],
    [{"name": "X", "logo": "../placeholder.svg"}],
    [{"name": "X", "logo": "missing.svg"}],
    [{"name": "X", "logo": "placeholder.svg", "width": 0}],
    [{"link": "https://example.com/"}],
    {"name": "X"},
])
def test_a_bad_entry_stops_the_build(build_site, tmp_path, entries):
    with pytest.raises(SystemExit):
        build_site.load_sponsors("test-ed", _sponsor_dir(tmp_path, entries))


def test_a_missing_edition_file_stops_the_build(build_site, tmp_path):
    with pytest.raises(SystemExit):
        build_site.load_sponsors("other-ed", _sponsor_dir(tmp_path, []))


def test_every_published_edition_has_a_valid_list(build_site):
    for eid in build_site.PAGE:
        assert isinstance(build_site.load_sponsors(eid), list)


# ── lan-web ────────────────────────────────────────────────────────────────

def _built(tmp_path, build_site, entries, edition="test-ed"):
    lst = build_site.load_sponsors("test-ed", _sponsor_dir(tmp_path, entries))
    d = tmp_path / "dist" / "assets" / "sponsors"
    d.mkdir(parents=True)
    (d / f"{edition}.json").write_text(json.dumps(lst), encoding="utf-8")
    return str(tmp_path / "dist")


def _use(monkeypatch, site_dir):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, site_dir=site_dir, edition="test-ed"))


def _strip_html():
    request = SimpleNamespace(state=SimpleNamespace())
    return templates.env.get_template("_sponsor_strip.html").render(request=request)


def test_lan_web_strip_renders_from_the_built_list(build_site, tmp_path, monkeypatch):
    _use(monkeypatch, _built(tmp_path, build_site, SAMPLE))
    html = _strip_html()
    assert 'class="sponsor-strip"' in html and 'href="https://example.com/"' in html
    assert 'mask-image:url("data:image/svg+xml;base64,' in html and "aspect-ratio:120/40" in html
    assert "style=" not in html
    assert "A Person" not in html


def test_lan_web_strip_is_absent_when_the_list_is_empty(build_site, tmp_path, monkeypatch):
    _use(monkeypatch, _built(tmp_path, build_site, []))
    assert "sponsor-strip" not in _strip_html()


def test_lan_web_strip_is_absent_without_a_site_or_a_file(tmp_path, monkeypatch):
    _use(monkeypatch, "")
    assert sponsors.logos() == []
    _use(monkeypatch, str(tmp_path))
    assert sponsors.logos() == []
    assert "sponsor-strip" not in _strip_html()


def test_lan_web_drops_a_link_that_is_not_https(tmp_path, monkeypatch):
    d = tmp_path / "assets" / "sponsors"
    d.mkdir(parents=True)
    (d / "test-ed.json").write_text(json.dumps([
        {"name": "X", "link": "javascript:alert(1)", "logo": "data:image/svg+xml;base64,AA=="},
        {"name": "Y", "logo": "https://example.com/not-inlined.svg"},
    ]), encoding="utf-8")
    _use(monkeypatch, str(tmp_path))
    got = sponsors.logos()
    assert [s["name"] for s in got] == ["X"] and got[0]["link"] is None


def test_the_shared_footer_carries_the_strip():
    src = Path(templates.env.loader.get_source(templates.env, "_site_footer.html")[1]).read_text(
        encoding="utf-8")
    footer = src[src.index("<footer"):src.index("</footer>")]
    assert '{% include "_sponsor_strip.html" %}' in footer


@pytest.mark.parametrize("entries,shown", [(SAMPLE, True), ([], False)])
def test_a_public_page_carries_the_strip_only_with_a_list(build_site, tmp_path, monkeypatch,
                                                          client, entries, shown):
    from app import db
    _use(monkeypatch, _built(tmp_path, build_site, entries))
    monkeypatch.setattr(db, "query_one", lambda *a, **k: None)
    monkeypatch.setattr(db, "query_all", lambda *a, **k: [])
    r = client.get("/rules")
    assert r.status_code == 200 and "Rules" in r.text           # control: the page rendered
    assert ('<ul class="sponsor-strip"' in r.text) is shown
