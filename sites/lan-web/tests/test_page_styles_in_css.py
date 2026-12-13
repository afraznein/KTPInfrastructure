"""Schedule, Playoffs, Awards, My profile and four staff pages carry their look in
site.css, not in style="" attributes. What is left inline is data: the width of an
award's vote bar and the height of the bracket tree."""
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
TEMPLATES = APP / "templates"
SITE_CSS = (APP / "static" / "site.css").read_text(encoding="utf-8")
# Template -> inline styles it may still carry, each computed from the page's data.
PAGES = {"schedule.html": 0, "bracket.html": 1, "awards.html": 1, "me.html": 0,
         "admin.html": 0, "admin_rosters.html": 0, "admin_rules.html": 0,
         "admin_staff_access.html": 0}


@pytest.mark.parametrize("name", sorted(PAGES))
def test_only_data_driven_inline_styles_are_left(name):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    assert "{% extends" in text                        # control: the file was read
    styles = re.findall(r'style="([^"]*)"', text)
    assert all("{{" in s for s in styles), styles
    assert len(styles) == PAGES[name]


def test_every_utility_class_the_pages_use_is_defined():
    used = set()
    for name in PAGES:
        for attr in re.findall(r'class="([^"]*)"', (TEMPLATES / name).read_text(encoding="utf-8")):
            used.update(re.findall(r"(?<![\w-])u-[\w-]+", attr))
    assert len(used) > 20                               # control: the scan found the classes
    missing = sorted(c for c in used if not re.search(r"^\." + re.escape(c) + r"(?![\w-])[^{\n]*\{", SITE_CSS, re.M))
    assert missing == []
