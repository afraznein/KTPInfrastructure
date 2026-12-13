"""Schedule, Playoffs, Awards, My profile and four staff pages carry their look in
site.css, not in style="" attributes. Values computed from data (an award's vote
bar, the bracket tree's height) go in a nonce'd <style> block instead."""
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
TEMPLATES = APP / "templates"
SITE_CSS = (APP / "static" / "site.css").read_text(encoding="utf-8")
PAGES = ["schedule.html", "bracket.html", "awards.html", "me.html", "admin.html",
         "admin_rosters.html", "admin_rules.html", "admin_staff_access.html"]


@pytest.mark.parametrize("name", sorted(PAGES))
def test_no_inline_styles_are_left(name):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    assert "{% extends" in text                        # control: the file was read
    assert re.findall(r'style="([^"]*)"', text) == []


def test_every_utility_class_the_pages_use_is_defined():
    used = set()
    for name in PAGES:
        for attr in re.findall(r'class="([^"]*)"', (TEMPLATES / name).read_text(encoding="utf-8")):
            used.update(re.findall(r"(?<![\w-])u-[\w-]+", attr))
    assert len(used) > 20                               # control: the scan found the classes
    missing = sorted(c for c in used if not re.search(r"^\." + re.escape(c) + r"(?![\w-])[^{\n]*\{", SITE_CSS, re.M))
    assert missing == []
