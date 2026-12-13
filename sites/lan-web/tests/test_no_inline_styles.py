"""The page policy allows no inline styles, so the templates carry none: their look
lives in the stylesheets, and the few values computed from data go in a
<style> block that carries the request's nonce."""
import re
from pathlib import Path

import pytest

from app import security
from app.templating import css_num, css_url
from test_confirm_no_script_injection import fake  # noqa: F401

APP = Path(__file__).resolve().parents[1] / "app"
TEMPLATES = sorted((APP / "templates").glob("*.html"))
STATIC = APP / "static"
NONCED = '<style nonce="{{ csp_nonce(request) }}">'


def _text(p):
    return p.read_text(encoding="utf-8")


def test_the_policy_refuses_inline_styles():
    pol = dict(p.strip().split(" ", 1) for p in security.page_policy("abc").split(";"))
    assert pol["style-src"] == "'self' 'nonce-abc'"
    assert "'unsafe-inline'" not in security.page_policy("abc")


@pytest.mark.parametrize("tpl", TEMPLATES, ids=lambda p: p.name)
def test_no_template_has_a_style_attribute(tpl):
    assert re.findall(r"\sstyle\s*=", _text(tpl)) == []


@pytest.mark.parametrize("tpl", TEMPLATES, ids=lambda p: p.name)
def test_every_style_block_carries_the_nonce(tpl):
    tags = re.findall(r"<style\b[^>]*>", _text(tpl), re.I)
    assert all(t == NONCED for t in tags), tags


def test_the_scan_can_see_what_it_refuses():
    # control: both patterns fire on the markup they are meant to refuse
    assert re.findall(r"\sstyle\s*=", '<p class="x" style="color:red">')
    assert re.findall(r"<style\b[^>]*>", "<style>", re.I) != [NONCED]
    assert len(TEMPLATES) > 40


def test_no_python_builds_markup_with_a_style_attribute():
    hits = [str(p.relative_to(APP)) for p in APP.rglob("*.py")
            if re.search(r"""\sstyle=["']""", _text(p))]
    assert hits == []


def test_every_utility_class_a_template_uses_is_defined():
    site = _text(STATIC / "site.css")
    used = set()
    for tpl in TEMPLATES:
        for attr in re.findall(r'class="([^"]*)"', _text(tpl)):
            used.update(re.findall(r"(?<![\w-])u-[\w-]+", re.sub(r"\{\{.*?\}\}", " ", attr)))
            used.update(re.findall(r"'(u-[\w-]+)'", attr))
    assert len(used) > 40                               # control: the scan found the classes
    missing = sorted(c for c in used if not re.search(r"^\." + re.escape(c) + r"(?![\w-])[^{\n]*\{", site, re.M))
    assert missing == []


def test_the_moved_page_rules_load_after_the_shared_sheet():
    base = _text(APP / "templates" / "base.html")
    assert base.index("path='chrome.css'") < base.index("path='pages.css'")
    assert ".bkt-tree" in _text(STATIC / "pages.css")


@pytest.mark.parametrize("path", ["/watch", "/rules"])
def test_a_rendered_page_has_no_style_attribute_and_nonced_blocks(client, fake, path):  # noqa: F811
    r = client.get(path)
    assert r.status_code == 200
    nonce = re.search(r"style-src 'self' 'nonce-([^']+)'", r.headers["content-security-policy"]).group(1)
    assert re.findall(r"<[a-z][^>]*\sstyle=", r.text) == []
    assert all(f'nonce="{nonce}"' in t for t in re.findall(r"<style\b[^>]*>", r.text))


def test_css_url_cannot_close_the_style_block():
    out = str(css_url('data:image/svg+xml,<svg>"</style><script>x</script>\\'))
    assert "<" not in out and out.startswith('url("') and out.endswith('")')
    assert '\\"' in out and "\\\\" in out
    assert str(css_url("data:image/png;base64,AAA=")) == 'url("data:image/png;base64,AAA=")'


@pytest.mark.parametrize("value,default,want", [(120, 3, "120"), (None, 3, "3"), ("2.5", 1, "2.5"),
                                                ("1;}x{", 1, "1"), (0, 3, "3")])
def test_css_num_only_writes_a_number(value, default, want):
    assert str(css_num(value, default)) == want
