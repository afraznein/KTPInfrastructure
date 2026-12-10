"""The staff registration page: a search and filter, times a person can read,
a reason on every unapprove, and a paid mark that reads as paid without a
tooltip. Through the real routes against SQLite."""
import datetime
import re
import zoneinfo

import pytest

from app import admin_registration_view as view
from app import common, paid
from app.routes import registration_routes
from test_team_registration import (ADMIN, CAPTAIN, cfg, post, register, sdb,  # noqa: F401
                                    sign_in, team_with_invite)


@pytest.fixture
def dms(monkeypatch):
    sent = []
    monkeypatch.setattr(registration_routes.notify, "notify_captains",
                        lambda ids, text: sent.append((list(ids), text)) or 0)
    return sent


@pytest.fixture
def team(client, sdb, cfg, monkeypatch):
    monkeypatch.setattr(paid, "settings", registration_routes.settings)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    sign_in(client, ADMIN, "staff")
    return tid


# ── unapprove takes a reason ───────────────────────────────────────────────
def test_unapprove_without_a_reason_is_refused_and_changes_nothing(client, sdb, team, dms):
    assert post(client, "/admin/registration/approve", team_id=str(team), approve="1").status_code == 303
    before = sdb.count("lan_admin_audit")
    r = post(client, "/admin/registration/approve", team_id=str(team), reason="   ")
    assert r.status_code == 400
    assert sdb.one("SELECT approved_at FROM lan_teams")["approved_at"] is not None
    assert sdb.count("lan_admin_audit") == before and len(dms) == 1


def test_unapprove_records_the_reason_and_tells_the_captain(client, sdb, team, dms):
    post(client, "/admin/registration/approve", team_id=str(team), approve="1")
    r = post(client, "/admin/registration/approve", team_id=str(team), reason="roster  is short a rifle")
    assert r.status_code == 303
    assert sdb.one("SELECT approved_at FROM lan_teams")["approved_at"] is None
    row = sdb.one("SELECT action, new_value FROM lan_admin_audit WHERE action='team_unapprove'")
    assert row["new_value"] == "pending: roster is short a rifle"
    assert "roster is short a rifle" in dms[-1][1]


def test_the_reason_cannot_shape_the_captains_dm(client, sdb, team, dms):
    post(client, "/admin/registration/approve", team_id=str(team), approve="1")
    post(client, "/admin/registration/approve", team_id=str(team), reason="see [rules](https://x.invalid) **now**")
    text = dms[-1][1]
    assert "Staff gave this reason:" in text                        # control: the unapprove DM was sent
    assert "[rules](" not in text and "**now**" not in text


def test_the_page_asks_for_the_reason_and_confirms(client, sdb, team):
    post(client, "/admin/registration/approve", team_id=str(team), approve="1")
    page = client.get("/admin/registration").text
    form = re.search(r'<form[^>]*data-confirm="Send Alpha back to awaiting approval[^>]*>.*?</form>', page, re.S)
    assert form and 'name="reason" required' in form.group(0)


# ── search and filter ──────────────────────────────────────────────────────
@pytest.mark.parametrize("q,shown", [("alp", True), ("CAP", True), ("STEAM_0:1:11111", True), ("zulu", False)])
def test_search_matches_team_player_and_steamid(client, team, q, shown):
    page = client.get("/admin/registration", params={"q": q}).text
    assert ('id="team-' in page) is shown
    if not shown:
        assert "No team matches that search." in page


def test_filter_by_state(client, team):
    assert "No team matches" in client.get("/admin/registration", params={"show": "approved"}).text
    assert "No team matches" not in client.get("/admin/registration", params={"show": "pending"}).text
    # an unknown filter is all teams, never an error
    assert client.get("/admin/registration", params={"show": "<x>"}).status_code == 200


def test_pick_filters_unpaid():
    teams = [{"name": "A", "players": [], "fee": {"unpaid": 2}, "registered_by": None},
             {"name": "B", "players": [], "fee": {"unpaid": 0}, "registered_by": None}]
    assert [t["name"] for t in view.pick(teams, "", "unpaid")] == ["A"]


# ── readable times ─────────────────────────────────────────────────────────
def test_a_database_time_reads_as_a_date_and_clock():
    assert view.when(datetime.datetime(2027, 6, 30, 23, 59)) == "30 Jun 2027, 11:59 PM"
    assert view.when(None) == ""


def test_a_zoned_time_is_shown_on_the_venue_clock(monkeypatch):
    monkeypatch.setattr(common, "event_tz", lambda name=None: zoneinfo.ZoneInfo("America/Denver"))
    t = datetime.datetime(2027, 7, 1, 5, 59, tzinfo=datetime.timezone.utc)
    assert view.when(t) == "30 Jun 2027, 11:59 PM MDT"


def test_the_page_prints_no_raw_timestamps(client, team):
    page = client.get("/admin/registration").text
    assert not re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", page)
    assert "registered " in page and "by cap" in page          # the registrant by name, not "discord <id>"


# ── the paid mark ──────────────────────────────────────────────────────────
def test_unpaid_is_an_outline_and_paying_needs_no_prompt(client, team, cfg):
    cfg(entry_fee="$40")
    page = client.get("/admin/registration").text
    assert 'class="fee-badge fee-unpaid"' in page and "Mark paid" in page
    form = re.search(r'<form[^>]*/admin/registration/paid"[^>]*>', page).group(0)
    assert "data-confirm" not in form


def test_paid_is_a_filled_badge_with_who_and_when_as_text(client, sdb, team, cfg):
    cfg(entry_fee="$40")
    pid = sdb.one("SELECT id FROM lan_players")["id"]
    assert post(client, "/admin/registration/paid", player_id=str(pid), paid="1").status_code == 303
    page = client.get("/admin/registration").text
    assert 'class="fee-badge fee-paid"' in page
    who = re.search(r'<span class="fee-who">([^<]*)</span>', page).group(1)
    assert f"discord {ADMIN}" in who and re.search(r"\d{1,2} \w{3} \d{4}, \d{1,2}:\d\d [AP]M", who)
    assert 'title="marked' not in page
    undo = re.search(r'<form[^>]*/admin/registration/paid"[^>]*>', page).group(0)
    assert 'data-confirm="Mark cap as NOT paid?' in undo
