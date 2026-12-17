"""The staff pages after the 2026-12-14 consolidation: one Logs page with two tabs
(the old Result audit URL redirects to its results tab), the regrouped sidebar,
and an "Edit roster" link from each Registration team to its anchor on Rosters.
The photo takedown block and the SteamID check tab are held in
test_admin_photo_requests.py and test_staff_free_agents_page.py."""
import datetime
import re

import pytest

from app import audit
from app.routes import admin_routes, registration_routes
from app.templating import templates
from app import schedule as sched
from conftest import sign_in
from test_admin_audit import as_staff, audit_db  # noqa: F401
from test_admin_redesign import STAFF as REDESIGN_STAFF, perm  # noqa: F401
from test_staff_registration_page import team  # noqa: F401
from test_team_registration import cfg, post, sdb  # noqa: F401

SIDEBAR = [
    ("Event", ["Run sheet", "Check-in", "Seeds", "Servers", "Placements"]),
    ("People", ["Registration", "Rosters", "Free agents", "Player identity"]),
    ("Records and checks", ["Logs", "Captain DMs", "Insights"]),
    ("Settings", ["Staff access", "Rules text", "Edition and terms"]),
    ("Public pages", ["Schedule", "Playoffs", "Map-skip poll", "Awards", "Photos", "News"]),
]
RESULT = {"id": 9, "scope": "schedule", "ref": "11", "actor": None, "prev_a": 1, "prev_b": 2,
          "new_a": 2, "new_b": 1, "prev_winner": None, "new_winner": None, "action": "edit",
          "created_at": datetime.datetime(2027, 6, 1, 21, 14)}


def _side(html):
    start = html.index('<nav class="staffnav"')
    return html[start:html.index("</nav>", start)]


def _groups(side):
    out = []
    for chunk in side.split('<span class="tag">')[1:]:
        name = chunk[:chunk.index("</span>")]
        labels = [re.sub(r"<[^>]+>|&#8599;", "", inner).strip()
                  for inner in re.findall(r"<a [^>]*>(.*?)</a>", chunk, re.S)]
        out.append((name, labels))
    return out


# ── sidebar ──────────────────────────────────────────────────────────────
def test_the_sidebar_is_regrouped_to_21_links(client, perm):
    perm.staff_ids.append(REDESIGN_STAFF)
    sign_in(client, REDESIGN_STAFF)
    groups = _groups(_side(client.get("/admin").text))
    assert groups == SIDEBAR
    assert sum(len(labels) for _, labels in groups) == 21


def test_retired_pages_have_no_sidebar_line(client, perm):
    perm.staff_ids.append(REDESIGN_STAFF)
    sign_in(client, REDESIGN_STAFF)
    side = _side(client.get("/admin").text)
    for gone in ("/admin/audit\"", "/admin/photo-requests", "/admin/registration/steam-check",
                 "/watch\"", "Result audit", "Staff log", "Photo takedowns", "SteamID check",
                 "Watch page"):
        assert gone not in side, gone
    assert 'href="http://testserver/announcements" class="staff-out"' in side


def test_non_master_staff_see_20_links(client, perm, monkeypatch):
    perm.staff_ids.append(REDESIGN_STAFF)
    sign_in(client, REDESIGN_STAFF)
    monkeypatch.setitem(templates.env.globals, "is_master_admin", lambda request: False)
    groups = dict(_groups(_side(client.get("/admin").text)))
    assert groups["Settings"] == ["Staff access", "Rules text"]
    assert sum(len(v) for v in groups.values()) == 20


# ── Logs ─────────────────────────────────────────────────────────────────
def _results(monkeypatch):
    monkeypatch.setattr(audit, "recent", lambda limit=200: [dict(RESULT)])
    monkeypatch.setattr(sched, "get_matches", lambda *a, **k: [
        {"id": 11, "round": 1, "a_name": "Alpha", "b_name": "Bravo", "team_a_id": 1, "team_b_id": 2}])


def test_the_old_result_audit_url_redirects_to_the_results_tab(client, audit_db):  # noqa: F811
    as_staff(audit_db, client)
    r = client.get("/admin/audit", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "http://testserver/admin/audit-log?view=results"


def test_the_old_result_audit_url_is_still_staff_only(client, audit_db):  # noqa: F811
    sign_in(client, 155592212300824576)
    assert client.get("/admin/audit", follow_redirects=False).status_code == 403


def test_the_results_tab_lists_results_with_undo(client, audit_db, monkeypatch):  # noqa: F811
    _results(monkeypatch)
    audit_db.add("SELECT id, name FROM lan_teams", [])
    as_staff(audit_db, client)
    html = client.get("/admin/audit-log?view=results").text
    assert re.search(r"<h1[^>]*>Logs</h1>", html)
    assert 'class="on" aria-current="page">Match results</a>' in html
    assert 'aria-current="page">Staff changes</a>' not in html
    assert "R1: Alpha v Bravo" in html
    assert 'action="http://testserver/admin/audit/undo"' in html and 'name="audit_id" value="9"' in html
    assert "/admin/export/results-log.csv" in html
    assert 'name="action"' not in html                           # the staff filter is the other tab


def test_the_staff_tab_is_the_default(client, audit_db):  # noqa: F811
    audit_db.add("GROUP BY action", [])
    audit_db.add("COUNT(*) AS n FROM lan_admin_audit", {"n": 0})
    audit_db.add("FROM lan_admin_audit", [])
    as_staff(audit_db, client)
    html = client.get("/admin/audit-log").text
    assert 'class="on" aria-current="page">Staff changes</a>' in html
    assert '<a href="http://testserver/admin/audit-log?view=results" class="">Match results</a>' in html
    assert "/admin/export/staff-log.csv" in html and "/admin/audit/undo" not in html


def test_undo_returns_to_the_results_tab(client, audit_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(audit, "undo", lambda aid, me, request=None: None)
    as_staff(audit_db, client)
    r = client.post("/admin/audit/undo", data={"audit_id": "9"}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "http://testserver/admin/audit-log?view=results"


# ── Registration → Rosters ───────────────────────────────────────────────
def _edit_links(html):
    return re.findall(r'<a href="http://testserver/admin/rosters#team-(\d+)"[^>]*>Edit roster</a>', html)


def test_each_registration_team_links_its_roster_anchor(client, sdb, team, monkeypatch):  # noqa: F811
    reg = client.get("/admin/registration").text
    assert _edit_links(reg) == [str(team)]                         # a team waiting for approval
    post(client, "/admin/registration/approve", team_id=str(team), approve="1")
    reg = client.get("/admin/registration").text
    assert _edit_links(reg) == [str(team)]                         # and once approved
    # Rosters reads the edition from its own module; give it the one the team was registered in.
    monkeypatch.setattr(admin_routes, "settings", registration_routes.settings)
    rosters = client.get("/admin/rosters").text
    assert f'<summary class="adm-team-sum" id="team-{team}">' in rosters
    assert "t.parentNode.open = true" in rosters                   # the anchor opens its team
