"""Staff pages: every control has a name a screen reader can say, column
headers are headers, and the one-click acts that change something ask first."""
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app import db
from app import schedule as sched
from conftest import sign_in

TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"
STAFF_PAGES = sorted(TEMPLATES.glob("admin*.html"))
STAFF = 218890328273321984


class Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.label_depth, self.label_for, self.ids = 0, set(), {}
        self.unnamed, self.bare_th, self.in_thead = [], [], False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "label":
            self.label_depth += 1
            if a.get("for"):
                self.label_for.add(a["for"])
        elif tag == "thead":
            self.in_thead = True
        elif tag == "th" and self.in_thead and "scope" not in a:
            self.bare_th.append(self.getpos())
        elif tag in ("input", "select", "textarea"):
            if a.get("type") in ("hidden", "submit", "button"):
                return
            if self.label_depth or a.get("aria-label") or a.get("aria-labelledby"):
                return
            self.ids[a.get("id")] = self.getpos()
            if not a.get("id"):
                self.unnamed.append((a.get("name"), self.getpos()))

    def handle_endtag(self, tag):
        if tag == "label":
            self.label_depth = max(0, self.label_depth - 1)
        elif tag == "thead":
            self.in_thead = False


def scan(tpl):
    p = Controls()
    p.feed(tpl.read_text(encoding="utf-8"))
    p.unnamed += [(i, pos) for i, pos in p.ids.items() if i and i not in p.label_for]
    return p


def test_the_scan_finds_an_unnamed_control(tmp_path):
    # control: the checks below pass because the pages are labelled, not because the scan is blind
    bad = tmp_path / "x.html"
    bad.write_text('<form><input name="q" placeholder="search"></form>'
                   '<table><thead><tr><th>A</th></tr></thead></table>', encoding="utf-8")
    p = scan(bad)
    assert p.unnamed and p.bare_th


@pytest.mark.parametrize("tpl", [p for p in STAFF_PAGES if p.name != "admin_registration.html"],
                         ids=lambda p: p.name)
def test_every_staff_control_has_a_name(tpl):
    assert scan(tpl).unnamed == []


@pytest.mark.parametrize("tpl", [p for p in STAFF_PAGES if p.name != "admin_registration.html"],
                         ids=lambda p: p.name)
def test_staff_column_headers_are_scoped(tpl):
    p = scan(tpl)
    assert p.bare_th == []
    assert not re.search(r"<thead>\s*<tr>\s*<td", tpl.read_text(encoding="utf-8")), tpl.name


# ── confirms on /admin ────────────────────────────────────────────────────
class Seeded:
    def __init__(self):
        self.writes = []

    def query_all(self, sql, params=None):
        if "FROM lan_admins" in sql:
            return [{"discord_id": STAFF, "label": "staff"}]
        if "FROM lan_teams WHERE edition" in sql:
            return [{"id": 3, "name": "Fixture Rangers", "tag": "FXR", "seed": 1,
                     "registered_by": None, "approved_at": None}]
        if "FROM lan_players WHERE team_id" in sql:
            return [{"id": 31, "display_name": "fixture_cpt", "discord_id": None, "steam_id": None, "is_captain": 1},
                    {"id": 32, "display_name": "fixture_rifle", "discord_id": None, "steam_id": None, "is_captain": 0}]
        return []

    def query_one(self, sql, params=None):
        return None

    def execute(self, sql, params=None):
        self.writes.append(sql)

    def execute_all(self, statements):
        self.writes.extend(s for s, _ in statements)


def _staff_get(client, monkeypatch, path):
    s = Seeded()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    monkeypatch.setattr(sched, "get_matches", lambda *a: [])
    sign_in(client, STAFF)
    r = client.get(path)
    assert r.status_code == 200, r.text[:300]
    return r.text


@pytest.fixture
def admin_page(client, monkeypatch):
    return _staff_get(client, monkeypatch, "/admin")


@pytest.fixture
def rosters_page(client, monkeypatch):
    return _staff_get(client, monkeypatch, "/admin/rosters")


@pytest.fixture
def access_page(client, monkeypatch):
    return _staff_get(client, monkeypatch, "/admin/staff-access")


def _form(html, action):
    m = re.search(r'<form[^>]*action="[^"]*' + re.escape(action) + r'"[^>]*>', html)
    assert m, action
    return m.group(0)


def test_remove_player_asks_and_warns_about_a_captain(rosters_page):
    forms = re.findall(r'<form[^>]*action="[^"]*/admin/player/delete"[^>]*>', rosters_page)
    assert len(forms) == 2 and all("data-confirm=" in f for f in forms)
    assert any("CAPTAIN" in f and "fixture_cpt" in f for f in forms)
    assert any("Remove fixture_rifle from Fixture Rangers?" in f for f in forms)


def test_make_captain_asks_first(rosters_page):
    assert "data-confirm=\"Make fixture_rifle the captain of Fixture Rangers?" in _form(rosters_page, "/admin/player/captain")


def test_every_publish_toggle_asks_and_names_what_it_shows(admin_page):
    forms = re.findall(r'<form[^>]*action="[^"]*/admin/publish"[^>]*>', admin_page)
    assert len(forms) == 6 and all("data-confirm=" in f for f in forms)
    assert any("Publish the Saturday schedule" in f for f in forms)


def test_grant_staff_asks_first(access_page):
    assert access_page.count('data-confirm="Give this') >= 1


def test_each_roster_is_a_closed_disclosure(rosters_page):
    assert '<details class="unit-card adm-team"' in rosters_page
    assert "fixture_rifle" in rosters_page          # still on the page, just folded
