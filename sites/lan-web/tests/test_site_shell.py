"""Every lan-web shell (event pages, registration pages, report pages) carries the
same header and footer: one brand, one label set in one order, and a sign-in
link that comes back to the page it was clicked on."""
import dataclasses
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from app import config, match_reports, report_stats
from conftest import sign_in

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
LABELS = ["Home", "Register", "Free agents", "Teams", "News", "Rules"]


@pytest.fixture
def cfg(monkeypatch):
    def set_(**kw):
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **kw))
    return set_


@pytest.fixture
def pages(client, fake_db, monkeypatch, cfg):
    """One page per shell, rendered against stand-ins."""
    from app import registration as reg
    cfg(registration_enabled=True)
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_announcements", [])
    monkeypatch.setattr(reg, "public_teams", lambda: [])
    monkeypatch.setattr(reg, "pending_count", lambda: 0)
    monkeypatch.setattr(reg, "team_count", lambda: 0)
    monkeypatch.setattr(reg, "seats", lambda: {"taken": 0, "total": 72, "full": False})
    monkeypatch.setattr(match_reports, "access", lambda request: (False, False))
    monkeypatch.setattr(match_reports, "listing", lambda staff, published: [])
    monkeypatch.setattr(report_stats, "rows", lambda *a: [])

    def get(path):
        r = client.get(path)
        assert r.status_code == 200, (path, r.text[:300])
        return r.text
    return get


SHELLS = ["/rules", "/registration", "/reports/", "/stats?edition=x"]


def _nav(html, cls="site-nav"):
    start = html.index(f'<nav class="{cls}"')
    return html[start:html.index("</nav>", start)]


def _labels(nav):
    links = nav.split('class="site-links"', 1)[1]
    return re.findall(r">([^<>]+)</a>", links)


@pytest.mark.parametrize("path", SHELLS)
def test_every_shell_has_the_same_brand_and_labels_in_order(pages, path):
    nav = _nav(pages(path))
    assert '<a class="site-brand" href="http://testserver/"><span class="k">WSDoD</span> — World Series of DoD</a>' in nav
    assert _labels(nav) == LABELS, path


@pytest.mark.parametrize("path", SHELLS)
def test_every_shell_has_the_three_part_footer(pages, path):
    foot = pages(path).split('class="site-foot"', 1)[1]
    for part in ("What this is", "Elsewhere", "Support KTP"):
        assert part in foot, (path, part)
    for href in ("https://ktpleague.gg/", "https://discord.gg/", "http://testserver/#feedback",
                 "https://github.com/sponsors/afraznein"):
        assert href in foot, (path, href)


@pytest.mark.parametrize("path", SHELLS)
def test_sign_in_returns_to_the_page_it_was_clicked_on(pages, path):
    nav = _nav(pages(path))
    href = re.search(r'<a class="who" id="nav-signin" href="([^"]+)">Sign in<span class="who-long"> with <b>Discord</b></span></a>', nav).group(1)
    url = urlsplit(href.replace("&amp;", "&"))
    assert url.path == "/login"
    assert parse_qs(url.query)["next"] == [path]


def test_registration_links_leave_the_nav_while_registration_is_off(pages, cfg):
    cfg(registration_enabled=False)
    labels = _labels(_nav(pages("/rules")))
    assert labels == ["Home", "Teams", "News", "Rules"]


def test_the_current_page_is_marked(pages):
    nav = _nav(pages("/rules"))
    assert 'href="http://testserver/rules" class="on" aria-current="page">Rules</a>' in nav
    assert nav.count('aria-current="page"') == 1


def test_signed_in_shows_sign_out_carrying_next(client, fake_db, cfg):
    cfg(registration_enabled=False)
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", None)
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    sign_in(client, 7, "someone")
    nav = _nav(client.get("/rules").text)
    assert '<b class="who-name" id="nav-who">someone</b>' in nav and "Sign in" not in nav
    assert 'action="http://testserver/logout?next=/rules"' in nav
    assert ">Staff</a>" not in nav


def test_staff_get_the_staff_link_last(client, fake_db, cfg):
    cfg(registration_enabled=False)
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", None)
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": 7, "label": "x"}])
    sign_in(client, 7, "someone")
    labels = _labels(_nav(client.get("/rules").text))
    assert labels == ["Home", "Teams", "News", "Rules", "Staff"]


def test_the_brand_is_not_flush_against_a_phone_edge():
    """`nav .row { padding: 10px 0 }` under 640px wiped .wrap's side padding."""
    prop = (STATIC / "property.css").read_text(encoding="utf-8")
    assert "nav .row { padding-block: 10px;" in prop
    assert not re.search(r"nav \.row\s*\{\s*padding:\s*10px 0", prop)
    chrome = (STATIC / "chrome.css").read_text(encoding="utf-8")
    assert re.search(r"\.site-wrap \{[^}]*padding-inline: 22px", chrome)
    assert re.search(r"\.site-wrap \{ padding-inline: 16px; \}", chrome)


def test_phone_link_rows_scroll_instead_of_stacking():
    """Five rows of wrapped pills put the first heading below the fold on a phone."""
    chrome = (STATIC / "chrome.css").read_text(encoding="utf-8")
    phone = chrome.split("@media (max-width: 860px)", 1)[1]
    rule = re.search(r"\.site-links \{([^}]*)\}", phone).group(1)
    assert "flex-wrap: nowrap" in rule and "overflow-x: auto" in rule
    # The event row and the edition chips are one scrolling line at every width.
    for sel in (r"\.site-scroll", r"\.site-edrow"):
        rule = re.search("\n" + sel + r" \{([^}]*)\}", chrome).group(1)
        assert "flex-wrap: nowrap" in rule and "overflow-x: auto" in rule, sel


def test_on_a_phone_sign_in_shortens_so_it_shares_the_brand_line():
    """Brand plus "Sign in with Discord" does not fit one 390px line."""
    chrome = (STATIC / "chrome.css").read_text(encoding="utf-8")
    phone = chrome.split("/* Phones: brand and sign-in", 1)[1]
    assert re.search(r"\.who-long, \.site-nav \.who \.who-name \{ display: none; \}", phone)

# ── the event-weekend row ────────────────────────────────────────────────
EVENT = ["/schedule", "/bracket", "/seeds", "/mapskip", "/stations", "/watch", "/checkin",
         "/placements", "/demos", "/awards", "/gallery", "/reports/", "/stats"]


@pytest.fixture
def undrawn(fake_db):
    fake_db.add("FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id", None)
    return fake_db


@pytest.mark.parametrize("path", SHELLS)
def test_before_the_draw_the_public_gets_no_event_row(pages, undrawn, path):
    html = pages(path)
    assert '<nav class="site-event"' not in html, path
    header = re.split(r'<main|<div class="wrap">', html.split('<nav class="site-nav"', 1)[1])[0]
    for href in ("/schedule", "/mapskip", "/stations", "/watch", "/checkin"):
        assert f'href="http://testserver{href}"' not in header, (path, href)


@pytest.mark.parametrize("path", SHELLS)
def test_once_drawn_every_shell_shows_the_event_row(pages, path):
    row = _nav(pages(path), "site-event")
    for href in EVENT:
        assert f'href="http://testserver{href}"' in row, (path, href)


def test_staff_get_no_event_row_before_the_draw(client, undrawn, cfg):
    """Staff see the header everyone sees until the draw; /admin reaches those pages."""
    cfg(registration_enabled=False)
    undrawn.add("FROM lan_settings", None)
    undrawn.add("FROM lan_players p", None)
    undrawn.add("FROM lan_admins ORDER BY added_at", [{"discord_id": 7, "label": "x"}])
    sign_in(client, 7, "someone")
    html = client.get("/rules").text
    assert ">Staff</a>" in _nav(html)
    assert 'class="site-event"' not in html


def test_report_pages_lead_home_and_not_to_an_undrawn_schedule(pages, undrawn):
    html = pages("/stats")
    assert 'href="http://testserver/">Home</a>' in html
    assert 'href="http://testserver/schedule"' not in html


# ── /rules before the field is known ─────────────────────────────────────
def test_rules_before_the_draw_state_no_format_or_clock_times(pages, undrawn, cfg):
    cfg(registration_enabled=True, team_cap=12)
    html = pages("/rules")
    assert "The format is set once the field is" in html
    assert "Up to 12 teams" in html
    for stale in ("10 teams", "Play-in", "11:00", "8:30", "food break", "Quarterfinals"):
        assert stale not in html, stale
    assert "Tournament Rules" in html and "Code of Conduct" in html  # control: the rules stay


def test_rules_once_drawn_show_the_format(pages):
    html = pages("/rules")
    assert "The format is set once the field is" not in html
    assert "Shape of the weekend" in html


def test_staff_see_the_format_before_the_draw_with_a_note(client, undrawn, cfg):
    cfg(registration_enabled=False)
    undrawn.add("FROM lan_settings", None)
    undrawn.add("FROM lan_players p", None)
    undrawn.add("FROM lan_admins ORDER BY added_at", [{"discord_id": 7, "label": "x"}])
    sign_in(client, 7, "someone")
    html = client.get("/rules").text
    assert "Shape of the weekend" in html and "the public sees only the settled facts" in html


def test_registration_is_for_signing_up_and_points_at_teams(pages):
    html = pages("/registration")
    assert "<h1>Team <span" in html and "Registered teams" not in html
    assert 'class="teamgrid' not in html
    assert 'href="http://testserver/teams"><b>0</b> approved teams</a>' in html


# ── plain copy, headings, titles and heads ───────────────────────────────
TEMPLATES = STATIC.parent / "templates"
HEADS = ['<link rel="icon" href="/favicon.ico" sizes="any">',
         '<link rel="icon" href="/assets/icon.svg" type="image/svg+xml">',
         '<link rel="apple-touch-icon" href="/assets/icon-180.png">',
         '<meta property="og:image" content="https://dodworldseries.com/assets/share.png">',
         '<meta name="twitter:card" content="summary_large_image">',
         '<meta name="theme-color" content="#171c0a">']


@pytest.mark.parametrize("path", SHELLS)
def test_every_shell_links_the_icons_and_share_card(pages, path):
    head = pages(path).split("</head>", 1)[0]
    for tag in HEADS:
        assert head.count(tag) == 1, (path, tag)


@pytest.mark.parametrize("path,title", [
    ("/rules", "Rules · Philly 2026 · WSDoD"),
    ("/registration", "Team registration · Philly 2026 · WSDoD"),
    ("/reports/", "Match reports · Philly 2026 · WSDoD"),
])
def test_titles_follow_one_pattern_and_feed_the_share_card(pages, cfg, path, title):
    cfg(edition="philly-2026", edition_name="")
    head = pages(path).split("</head>", 1)[0]
    assert f"<title>{title}</title>" in head
    assert f'<meta property="og:title" content="{title}">' in head


@pytest.mark.parametrize("path", ["/rules", "/registration", "/teams", "/announcements"])
def test_public_pages_have_their_own_description(pages, monkeypatch, path):
    from app.routes import public
    monkeypatch.setattr(public, "get_rosters", lambda: [])
    head = pages(path).split("</head>", 1)[0]
    desc = re.search(r'<meta name="description" content="([^"]+)">', head).group(1)
    assert "event pages, results and staff tools" not in desc and len(desc) > 30, (path, desc)


@pytest.mark.parametrize("path", SHELLS + ["/teams", "/announcements"])
def test_every_page_has_exactly_one_h1(pages, monkeypatch, path):
    from app.routes import public
    monkeypatch.setattr(public, "get_rosters", lambda: [])
    html = pages(path)
    assert len(re.findall(r"<h1[ >]", html)) == 1, path


def test_the_registration_page_is_findable_and_personal_pages_are_not(pages):
    assert 'name="robots"' not in pages("/registration").split("</head>", 1)[0]
    assert '<meta name="robots" content="noindex">' in (TEMPLATES / "reg_base.html").read_text(encoding="utf-8")


def test_no_template_carries_chapter_numbers_or_mock_military_stamps():
    for p in TEMPLATES.glob("*.html"):
        src = p.read_text(encoding="utf-8")
        assert 'class="chapter-num"' not in src, p.name
        for stamp in ("EYES ONLY", "REPORT FOR DUTY", "BINDING ON ALL UNITS", "SIGNAL CORPS",
                      "Hold position", "UNLINKED", "ROSTERS PENDING", "command archive", "NO SIGNAL"):
            assert stamp not in src, (p.name, stamp)


def test_an_empty_announcements_page_points_at_discord(pages):
    html = pages("/announcements")
    assert "Nothing has been announced yet." in html
    assert 'pending-note neutral' in html and 'href="https://discord.gg/' in html.split("<main", 1)[1].split("</main>", 1)[0]
