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


def test_signed_in_nav_pill_shrinks_and_truncates():
    """A long Discord name plus team name pushed every event page sideways, then
    wrapped out of the fixed-height bar and ran under the links. The pill now takes
    what the links leave and its name and team end in an ellipsis."""
    chrome = (STATIC / "chrome.css").read_text(encoding="utf-8")
    assert re.search(r"\.site-nav \.who \{[^}]*flex: 0 1 auto; min-width: 0;", chrome)
    assert re.search(r"\.site-nav \.who-name, \.site-nav \.who-team \{[^}]*"
                     r"min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;", chrome)
    assert re.search(r"\.site-links \{[^}]*flex: 1 0 auto;", chrome)
    narrow = chrome.split("@media (max-width: 1023px)", 1)[1].split("\n}", 1)[0]
    assert "white-space: normal" not in narrow and "flex-wrap: wrap" not in narrow
    header = (TEMPLATES / "_site_header.html").read_text(encoding="utf-8")
    assert 'id="nav-who" title="{{ session_user.discord_name if _in }}"' in header


def test_match_list_stacks_on_phones():
    """A captain reports from the last column, which sat off-screen."""
    assert 'class="sched-matches"' in (TEMPLATES / "schedule.html").read_text(encoding="utf-8")
    phone = phone_blocks((STATIC / "site.css").read_text(encoding="utf-8"))
    assert re.search(r"table\.sched-matches[^{]*\{[^}]*display:\s*block", phone)
    assert re.search(r"table\.sched-matches thead\s*\{[^}]*display:\s*none", phone)


@pytest.mark.parametrize("tpl", ["_checkin_public.html", "schedule.html"])
def test_free_text_tables_wrap_on_phones(tpl):
    assert "cells-wrap" in (TEMPLATES / tpl).read_text(encoding="utf-8")
    assert re.search(r"table\.cells-wrap\s*\{[^}]*white-space:\s*normal",
                     phone_blocks((STATIC / "site.css").read_text(encoding="utf-8")))


# ── Staff pages: staff run the weekend from phones too ──────────────────────
STAFF_PAGES = sorted(p for p in TEMPLATES.glob("admin*.html"))


def test_staff_sidebar_folds_into_a_drawer_on_phones():
    css = (STATIC / "site.css").read_text(encoding="utf-8")
    fold = css.split("@media (max-width: 1023px)", 1)[1]
    assert re.search(r"nav\.staffnav \.staff-groups \{[^}]*display:\s*none", fold)
    assert re.search(r"\.staff-drawer-toggle:checked ~ \.staff-groups \{[^}]*display:\s*grid", fold)
    base = (TEMPLATES / "admin_base.html").read_text(encoding="utf-8")
    assert 'class="staff-drawer-toggle"' in base and 'for="staff-drawer"' in base


def test_admin_roster_rows_stack_on_phones():
    """Make captain, Remove and edit sat off the right edge at 390 px."""
    assert 'class="adm-roster"' in (TEMPLATES / "admin_rosters.html").read_text(encoding="utf-8")
    phone = phone_blocks((STATIC / "site.css").read_text(encoding="utf-8"))
    assert re.search(r"table\.adm-roster[^{]*\{[^}]*display:\s*block", phone)


def test_admin_rosters_collapse_per_team():
    """Every roster open made /admin about 9,000 px tall with eight teams."""
    html = (TEMPLATES / "admin_rosters.html").read_text(encoding="utf-8")
    assert '<details class="unit-card adm-team"' in html and 'class="adm-team-sum"' in html


def test_staff_form_controls_never_outgrow_the_screen():
    phone = phone_blocks((STATIC / "site.css").read_text(encoding="utf-8"))
    assert re.search(r"\.chapter-body form :is\([^)]*input[^{]*\{[^}]*max-width:\s*100%", phone)


@pytest.mark.parametrize("tpl", STAFF_PAGES, ids=lambda p: p.name)
def test_no_staff_control_demands_more_than_a_phone(tpl):
    # the announcement box's 22rem minimum alone pushed /admin past 390 px
    for m in re.finditer(r"min-width:\s*([\d.]+)(rem|px)", tpl.read_text(encoding="utf-8")):
        size = float(m.group(1)) * (16 if m.group(2) == "rem" else 1)
        assert size <= 240, (tpl.name, m.group(0))


def _site_phone():
    return phone_blocks((STATIC / "site.css").read_text(encoding="utf-8"))


def test_small_text_utilities_do_not_undo_16px_controls():
    """.u-fs11 and .u-fs12 are !important, so the plain 16px rule lost to them."""
    assert re.search(r":is\(input, select\):is\([^)]*\.u-fs11[^)]*\.u-fs12[^)]*\)\s*"
                     r"\{[^}]*font-size:\s*16px !important", _site_phone())
    pages = (STATIC / "pages.css").read_text(encoding="utf-8")
    assert re.search(r"\.bkt-li \.bkt-rep input \{[^}]*font-size:16px", pages)


def test_team_link_and_sign_out_are_separate_tap_targets():
    """They sit on two touching lines, and a miss on the team link signs you out."""
    phone = (STATIC / "chrome.css").read_text(encoding="utf-8").split("/* Phones: brand and sign-in", 1)[1]
    for selector in (r"#nav-team-link", r"#nav-signedin \.signout button"):
        assert re.search(selector + r" \{[^}]*display: block;[^}]*line-height: 24px", phone), selector


def test_card_grids_fit_a_320px_screen():
    """A fixed 300px minimum is wider than the 288px a 320px phone leaves."""
    css = (STATIC / "site.css").read_text(encoding="utf-8")
    assert css.count("minmax(min(300px, 100%), 1fr)") == 2
    assert "minmax(300px" not in css


def test_captain_dms_stack_on_phones():
    """What to do about a failed message is the last column."""
    tpl = (TEMPLATES / "admin_captain_dms.html").read_text(encoding="utf-8")
    assert tpl.count('class="table dm-stack"') == tpl.count("<table")
    assert re.search(r"table\.dm-stack, table\.dm-stack :is\(tbody, tr, td\) \{[^}]*display: block", _site_phone())


def test_identity_tables_scroll_inside_their_own_box():
    tpl = (TEMPLATES / "admin_identity.html").read_text(encoding="utf-8")
    assert tpl.count("<table") == len(re.findall(r'<div class="table-wrap">\s*<table', tpl))


@pytest.mark.parametrize("tpl", ["poll.html", "mappoll.html"])
def test_ballot_tables_wrap_long_names_on_phones(tpl):
    """An unwrapped name pushes that row's rank box off the screen."""
    assert '<table class="cells-wrap">' in (TEMPLATES / tpl).read_text(encoding="utf-8")
