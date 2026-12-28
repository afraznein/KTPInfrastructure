"""Staff insights: the page is staff-only, the stalls and funnel come from the
registration rows, traffic comes from the nightly file, and the run sheet's
Needs you now carries the stall lines until the event starts."""
import datetime
import json

import pytest

from app import config, insights, registration
from app import schedule as sched
from conftest import sign_in
from test_staff_a11y_confirms import STAFF, Seeded
from test_admin_audit import OTHER, as_staff, audit_db  # noqa: F401

TEAMS = [
    {"id": 1, "name": "Alpha", "tag": "A", "registered_by": 11, "approved_at": None,
     "checked_in_at": None, "age_h": 170, "players": 4, "open_invites": 2},
    {"id": 2, "name": "Bravo", "tag": None, "registered_by": 12, "approved_at": "2026-12-01",
     "checked_in_at": None, "age_h": 400, "players": 6, "open_invites": 0},
    {"id": 3, "name": "Charlie", "tag": None, "registered_by": 13, "approved_at": None,
     "checked_in_at": None, "age_h": 20, "players": 2, "open_invites": 1},
    {"id": 4, "name": "Staff Team", "tag": None, "registered_by": None, "approved_at": None,
     "checked_in_at": None, "age_h": None, "players": 7, "open_invites": 0},
]
INVITES = [
    {"label": "rifle guy", "team_id": 1, "send_count": 2, "accepted": 0, "revoked": 0,
     "age_h": 200, "accept_min": None},
    {"label": "mg", "team_id": 1, "send_count": 1, "accepted": 0, "revoked": 0,
     "age_h": 30, "accept_min": None},
    {"label": "sniper", "team_id": 3, "send_count": 1, "accepted": 0, "revoked": 0,
     "age_h": 5, "accept_min": None},
    {"label": "done1", "team_id": 2, "send_count": 1, "accepted": 1, "revoked": 0,
     "age_h": 300, "accept_min": 600},
    {"label": "done2", "team_id": 2, "send_count": 1, "accepted": 1, "revoked": 0,
     "age_h": 300, "accept_min": 1200},
    {"label": "gone", "team_id": 2, "send_count": 1, "accepted": 0, "revoked": 1,
     "age_h": 300, "accept_min": None},
]


@pytest.fixture
def reg_db(audit_db):  # noqa: F811
    # Ahead of audit_db's own rules, whose "FROM lan_players p" would answer the team query.
    audit_db.rules[:0] = [
        ("FROM lan_teams t WHERE t.edition=%s ORDER BY t.registered_at", TEAMS),
        ("FROM lan_invites i WHERE i.edition=%s", INVITES),
        ("action='team_unapprove'", [{"target": "team:3"}]),
        ("action IN ('team_refuse','team_unapprove')", []),
        ("SUM(accepted_rules_at IS NOT NULL)", {"n": 19, "rules": 15}),
        ("FROM lan_free_agents WHERE edition", {"n": 3}),
    ]
    return audit_db


@pytest.fixture
def traffic_file(tmp_path, monkeypatch):
    path = tmp_path / "daily.jsonl"
    monkeypatch.setattr(config, "settings",
                        config.Settings(**{**config.settings.__dict__, "insights_file": str(path)}))
    monkeypatch.setattr(insights, "settings", config.settings)
    return path


def test_the_page_is_staff_only(client, reg_db):
    r = client.get("/admin/insights")
    assert r.status_code == 403 and "LAN staff only" in r.text and "Stalled" not in r.text
    sign_in(client, OTHER)
    r = client.get("/admin/insights")
    assert r.status_code == 403 and "Stalled" not in r.text


def test_stalls_are_listed_oldest_first_with_ages(client, reg_db, traffic_file):
    as_staff(reg_db, client)
    r = client.get("/admin/insights")
    assert r.status_code == 200
    t = r.text
    assert t.index("Alpha [A]") < t.index("Charlie")
    assert "7 days" in t and "20 hours" in t
    assert "Sent back; waiting on the captain" in t
    assert t.count("data-stale") == 1
    assert "rifle guy" in t and "8 days" in t
    short = t[t.index('data-insights="short"'):]
    assert "Charlie" in short and "Alpha" in short and "Bravo" not in short
    assert "Staff Team" not in short


def test_the_funnel_counts_each_step(reg_db):
    rows = dict(insights.funnel(TEAMS, INVITES))
    assert rows["Teams registered by a captain"] == 3
    assert rows["Teams added by staff"] == 1
    assert rows["Invites sent"] == 6
    assert rows["Invites accepted"] == 2
    assert rows["Invites still open"] == 3
    assert rows["Invites cancelled"] == 1
    assert rows["Typical time from invite to acceptance"] == "15 hours"
    assert rows["Teams with 6 or more players"] == 2
    assert rows["Teams approved"] == 1
    assert rows["Teams waiting for approval"] == 2
    assert rows["Players who accepted the rules"] == 15
    assert rows["Free agents listed"] == 3


def test_no_traffic_file_says_so(client, reg_db, traffic_file):
    as_staff(reg_db, client)
    assert 'data-traffic="missing"' in client.get("/admin/insights").text


def test_traffic_rows_render_with_a_week_total_and_no_script(client, reg_db, traffic_file):
    today = datetime.date.today()
    rows = [{"day": (today - datetime.timedelta(days=d)).isoformat(), "visitors": 10 + d,
             "views": 40, "groups": {"/teams": 5}, "sources": {"discord": 2},
             "referrers": {"direct": 9}, "devices": {"phone": 4, "desktop": 6},
             "not_found": 1, "server_errors": 0} for d in range(1, 10)]
    traffic_file.write_text("".join(json.dumps(r) + "\n" for r in rows))
    as_staff(reg_db, client)
    t = client.get("/admin/insights").text
    assert "<strong>280</strong> page views" in t
    assert "40% on a phone" in t
    assert "<polyline" in t and "<script" not in t.split('data-insights="funnel"')[1]
    assert 'data-traffic="stale"' not in t


def test_an_old_file_is_called_stale(client, reg_db, traffic_file):
    traffic_file.write_text(json.dumps({"day": "2020-01-01", "visitors": 1, "views": 1}) + "\n")
    as_staff(reg_db, client)
    assert 'data-traffic="stale"' in client.get("/admin/insights").text


def test_needs_you_now_carries_the_stalls_before_the_event(monkeypatch, reg_db):
    monkeypatch.setattr(registration, "event_started", lambda now=None: False)
    n = insights.needs_you()
    assert n == {"oldest_waiting_h": 170, "stale_invites": 1, "short": 2, "min_roster": 6}
    monkeypatch.setattr(registration, "event_started", lambda now=None: True)
    assert insights.needs_you() is None


def test_needs_you_now_lines_render_on_the_staff_page(client, monkeypatch):
    s = Seeded()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr("app.db." + fn, getattr(s, fn))
    monkeypatch.setattr(sched, "get_matches", lambda *a: [])
    monkeypatch.setattr(insights, "needs_you", lambda: {
        "oldest_waiting_h": 170, "stale_invites": 1, "short": 2, "min_roster": 6})
    sign_in(client, STAFF)
    r = client.get("/admin")
    assert r.status_code == 200, r.text[:300]
    t = r.text
    assert 'id="needs-you"' in t
    assert "<strong>1</strong> invite unanswered for over a week" in t
    assert "<strong>2</strong> teams under 6 players" in t
    assert t.count("/admin/insights#stalled") == 2


def test_no_stalls_leave_the_staff_page_as_it_was(client, monkeypatch):
    s = Seeded()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr("app.db." + fn, getattr(s, fn))
    monkeypatch.setattr(sched, "get_matches", lambda *a: [])
    monkeypatch.setattr(insights, "needs_you", lambda: None)
    sign_in(client, STAFF)
    t = client.get("/admin").text
    assert 'id="run-sheet"' in t and "/admin/insights#stalled" not in t
