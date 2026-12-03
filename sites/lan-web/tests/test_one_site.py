"""The event pages and the registration pages link each other, match reports
are reachable from the event pages, and timestamps follow LAN_TIMEZONE."""
import dataclasses
import datetime

import pytest

from app import common, config, match_reports

ROUTES = ["/rules"]


@pytest.fixture
def cfg(monkeypatch):
    def set_(**kw):
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **kw))
    return set_


@pytest.fixture
def quiet(fake_db):
    fake_db.add("FROM lan_settings", None)
    return fake_db


def _secnav(html):
    start = html.index('<nav class="secnav"')
    return html[start:html.index("</nav>", start)]


# ── G14: the two navigations know each other ─────────────────────────────
def test_event_nav_offers_registration_once_it_is_switched_on(client, quiet, cfg):
    cfg(registration_enabled=True)
    nav = _secnav(client.get("/rules").text)
    assert 'href="http://testserver/registration"' in nav
    assert 'href="http://testserver/free-agents"' in nav


def test_event_nav_hides_registration_while_it_is_off(client, quiet, cfg):
    cfg(registration_enabled=False)
    nav = _secnav(client.get("/rules").text)
    assert "/registration" not in nav and "/free-agents" not in nav
    assert "/teams" in nav  # control: the nav itself rendered


def test_registration_nav_leads_to_the_event_pages(client, monkeypatch, fake_db):
    from app import registration as reg
    monkeypatch.setattr(reg, "public_teams", lambda: [])
    monkeypatch.setattr(reg, "pending_count", lambda: 0)
    monkeypatch.setattr(reg, "team_count", lambda: 0)
    monkeypatch.setattr(reg, "seats", lambda: {"taken": 0, "total": 108, "full": False})
    fake_db.add("FROM lan_settings", None)
    html = client.get("/registration").text
    nav = html[html.index("<nav>"):html.index("</nav>")]
    assert 'href="http://testserver/teams">Event pages' in nav


# ── G15: match reports are linked ────────────────────────────────────────
def test_event_nav_links_match_reports(client, quiet, cfg):
    cfg(registration_enabled=False)
    assert 'href="http://testserver/reports/"' in _secnav(client.get("/rules").text)


def test_reports_index_links_back_to_the_event(client, monkeypatch):
    monkeypatch.setattr(match_reports, "access", lambda request: (False, False))
    monkeypatch.setattr(match_reports, "listing", lambda staff, published: [])
    html = client.get("/reports/").text
    assert "No reports yet" in html
    assert 'href="http://testserver/schedule"' in html


@pytest.mark.parametrize("name", ["schedule.html", "bracket.html"])
def test_schedule_and_bracket_point_at_reports(name):
    from pathlib import Path
    src = (Path(common.__file__).parent / "templates" / name).read_text(encoding="utf-8")
    assert "url_for('match_reports_index')" in src


# ── G22: timestamps in the venue's zone ──────────────────────────────────
NOON_UTC = datetime.datetime(2027, 7, 17, 18, 0, tzinfo=datetime.timezone.utc)
WINTER_UTC = datetime.datetime(2027, 1, 15, 18, 0, tzinfo=datetime.timezone.utc)


def test_unset_keeps_the_old_fixed_edt_stamp(cfg):
    cfg(timezone="")
    assert common.now_local(NOON_UTC) == "17 JUL 2027 / 14:00 EDT"
    # Unchanged behaviour includes its quirk: no daylight-saving switch.
    assert common.now_local(WINTER_UTC) == "15 JAN 2027 / 14:00 EDT"


def test_a_configured_zone_is_used_with_its_own_abbreviation(cfg):
    cfg(timezone="America/Denver")
    assert common.now_local(NOON_UTC) == "17 JUL 2027 / 12:00 MDT"
    assert common.now_local(WINTER_UTC) == "15 JAN 2027 / 11:00 MST"


def test_an_unknown_zone_falls_back_rather_than_failing(cfg):
    cfg(timezone="Mars/Olympus_Mons")
    assert common.now_local(NOON_UTC) == "17 JUL 2027 / 14:00 EDT"


def test_the_page_footer_uses_the_configured_zone(client, quiet, cfg):
    cfg(timezone="America/Denver", registration_enabled=False)
    foot = client.get("/rules").text.split('class="lan-foot"', 1)[1]
    assert " MDT" in foot or " MST" in foot
    assert "EDT" not in foot


def test_the_timezone_setting_reads_lan_timezone(monkeypatch):
    monkeypatch.setenv("LAN_TIMEZONE", " America/Denver ")
    assert config.load().timezone == "America/Denver"
    monkeypatch.delenv("LAN_TIMEZONE")
    assert config.load().timezone == ""
