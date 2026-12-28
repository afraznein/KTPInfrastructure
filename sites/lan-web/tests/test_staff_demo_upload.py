"""Staff hold the HLTV demos, so they can upload with no roster place: filed
under Staff, with no team, and only on a match they pick."""
import dataclasses

import pytest

from app import auth, common, demos
from app.routes import demo_routes
from conftest import sign_in

STAFF = 900
DEMO = {"file": ("half1.dem", b"HLDEMO\x00\x00" + b"\x05\x00\x00\x00" + b"\x00" * 600)}


@pytest.fixture
def staff(client, fake_db, monkeypatch, tmp_path):
    monkeypatch.setattr(demo_routes, "settings",
                        dataclasses.replace(demo_routes.settings, demo_dir=str(tmp_path)))
    monkeypatch.setattr(auth, "current_identity", lambda r: None)
    monkeypatch.setattr(auth, "is_admin", lambda r: r.session.get(auth.SESSION_ID) == STAFF)
    monkeypatch.setattr(common, "require_running_edition", lambda key: None)
    monkeypatch.setattr(demo_routes.uploads, "demo_kind", lambda path: "zip")
    monkeypatch.setattr(demos.sched, "get_matches", lambda ed=None: [
        {"id": 12, "round": 2, "team_a_id": 1, "team_b_id": 2, "a_name": "Echo", "b_name": "Bravo"}])
    monkeypatch.setattr(demos.bracket, "get_bracket", lambda ed=None: [
        {"mkey": "QF1", "team_a_id": 1, "team_b_id": 2, "a_name": "Echo", "b_name": "Bravo"},
        {"mkey": "SF1", "team_a_id": 1, "team_b_id": None, "a_name": "Echo", "b_name": None}])
    sign_in(client, STAFF)
    return fake_db


def inserts(db):
    return [params for sql, params in db.writes if "INSERT INTO lan_demos" in sql]


def test_staff_upload_is_filed_under_staff_on_the_match(client, staff):
    r = client.post("/demos/upload", files=DEMO, data={"match": "sat:12"}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    (row,) = inserts(staff)
    assert row[1:6] == ("Staff", None, 12, None, "match") and row[8] == STAFF


@pytest.mark.parametrize("match", ["", "sat:99", "bkt:SF1", "gen:nope"])
def test_staff_must_pick_a_real_match(client, staff, match):
    r = client.post("/demos/upload", files=DEMO, data={"match": match}, follow_redirects=False)
    assert r.status_code == 400 and inserts(staff) == []


def test_someone_with_no_roster_place_still_cannot_upload(client, staff):
    client.cookies.clear()
    sign_in(client, 5)
    r = client.post("/demos/upload", files=DEMO, data={"match": "sat:12"}, follow_redirects=False)
    assert r.status_code == 403 and inserts(staff) == []


def test_staff_are_offered_the_form_and_every_match(client, staff, monkeypatch):
    monkeypatch.setattr(common, "held_page", lambda *a, **k: None)
    monkeypatch.setattr(demos, "listing", lambda *a, **k: [])
    staff.rules.insert(0, ("SELECT id, name FROM lan_teams", []))
    html = client.get("/demos").text
    assert 'value="sat:12"' in html and 'value="bkt:QF1"' in html and 'value="bkt:SF1"' not in html
    assert "ask staff to link you" not in html
