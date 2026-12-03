"""Phone-width guards. Venue PCs reimage on reboot, so sign-in, check-in,
reporting and the veto happen on phones; these hold the parts of that which a
template or stylesheet edit can silently undo."""
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
TEMPLATES = APP / "templates"
STATIC = APP / "static"

DOCUMENTS = sorted(p for p in TEMPLATES.glob("*.html")
                   if p.read_text(encoding="utf-8").lstrip().lower().startswith("<!doctype html"))


def phone_blocks(css: str) -> str:
    """The bodies of every narrow-screen @media block, concatenated."""
    out, i = [], 0
    for m in re.finditer(r"@media\s*\(max-width:\s*(\d+)px\)\s*\{", css):
        if int(m.group(1)) < 600 or m.start() < i:
            continue
        depth, j = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        out.append(css[m.end():j])
        i = j
    return "\n".join(out)


def test_there_are_documents_to_check():
    assert len(DOCUMENTS) >= 3, [p.name for p in DOCUMENTS]


@pytest.mark.parametrize("tpl", DOCUMENTS, ids=lambda p: p.name)
def test_every_page_document_sets_a_device_width_viewport(tpl):
    head = tpl.read_text(encoding="utf-8").split("</head>")[0]
    assert re.search(r'<meta name="viewport" content="width=device-width', head), tpl.name


@pytest.mark.parametrize("sheet", ["property.css", "site.css"])
def test_form_controls_are_16px_on_phones(sheet):
    """Below 16px, iOS Safari zooms the page on focus and leaves it zoomed."""
    assert "font-size: 16px" in phone_blocks((STATIC / sheet).read_text(encoding="utf-8")), sheet


def test_signed_in_nav_pill_may_wrap_on_phones():
    """A long Discord name plus team name pushed every event page sideways."""
    phone = phone_blocks((STATIC / "property.css").read_text(encoding="utf-8"))
    assert re.search(r"\.who\s*\{[^}]*white-space:\s*normal", phone)


def test_match_list_stacks_on_phones():
    """A captain reports from the last column, which sat off-screen."""
    assert 'class="sched-matches"' in (TEMPLATES / "schedule.html").read_text(encoding="utf-8")
    phone = phone_blocks((STATIC / "site.css").read_text(encoding="utf-8"))
    assert re.search(r"table\.sched-matches[^{]*\{[^}]*display:\s*block", phone)
    assert re.search(r"table\.sched-matches thead\s*\{[^}]*display:\s*none", phone)


@pytest.mark.parametrize("tpl", ["checkin.html", "team.html", "schedule.html"])
def test_free_text_tables_wrap_on_phones(tpl):
    assert "cells-wrap" in (TEMPLATES / tpl).read_text(encoding="utf-8")
    assert re.search(r"table\.cells-wrap\s*\{[^}]*white-space:\s*normal",
                     phone_blocks((STATIC / "site.css").read_text(encoding="utf-8")))
