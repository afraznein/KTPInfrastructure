"""Photo takedown requests, handled in a staff-only block at the top of Photos
(the separate queue page redirects there), and the demos page after its query
helpers moved to app/demos.py."""
import datetime

import pytest

from app import bracket
from app import schedule as sched
from conftest import sign_in

DID = 218890328273321984
IDENT = {"player_id": 1, "discord_id": DID, "discord_name": "nein", "display_name": "nein",
         "steam_id": "STEAM_0:0:1", "is_captain": 1, "team_id": 3,
         "team_name": "Price is Right", "team_tag": "PIR", "seed": 1}
REQUEST = {"id": 4, "photo_id": 7, "requested_by": DID, "requested_name": "nein",
           "reason": "my kid is in frame", "requested_ip": "203.0.113.7",
           "status": "pending", "handled_by": None, "handled_at": None,
           "created_at": datetime.datetime(2026, 8, 10, 18, 30),
           "stored_name": "000007.png", "caption": "team photo"}


@pytest.fixture
def page_db(fake_db, monkeypatch):
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", IDENT)
    monkeypatch.setattr(sched, "get_matches", lambda *a: [])
    monkeypatch.setattr(bracket, "get_bracket", lambda *a: [])
    return fake_db


PHOTO = {"id": 7, "edition": "x", "stored_name": "000007.png", "caption": "team photo",
         "uploaded_by": DID, "uploaded_ip": "203.0.113.9", "uploaded_name": "nein",
         "uploaded_at": datetime.datetime(2026, 8, 10, 18, 0), "roster_name": "nein"}
HANDLED = dict(REQUEST, id=5, status="handled", reason="old ask", handled_by=DID,
               handled_at=datetime.datetime(2026, 8, 11, 9, 0))


def gallery_db(page_db, staff):
    page_db.add("FROM lan_admins", [{"discord_id": DID, "label": "nein"}] if staff else [])
    # Ahead of the fixture's roster rule, which the uploader-name subquery would also match.
    page_db.rules.insert(0, ("FROM lan_photos ph WHERE", [PHOTO]))
    page_db.add("FROM lan_photo_removal_requests r", [REQUEST, HANDLED])
    return page_db


def test_old_queue_url_redirects_staff_to_the_photos_block(client, page_db):
    gallery_db(page_db, staff=True)
    sign_in(client, DID)
    r = client.get("/admin/photo-requests", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "http://testserver/gallery#takedowns"


def test_old_queue_url_is_still_staff_only(client, page_db):
    gallery_db(page_db, staff=False)
    sign_in(client, DID)
    assert client.get("/admin/photo-requests", follow_redirects=False).status_code == 403


def test_staff_see_open_requests_with_both_actions_on_photos(client, page_db):
    gallery_db(page_db, staff=True)
    sign_in(client, DID)
    html = client.get("/gallery").text
    block = html[html.index('id="takedowns"'):html.index("</section>", html.index('id="takedowns"'))]
    assert "my kid is in frame" in block and "(1 open)" in block
    item = block[block.index('<li class="takedown">'):block.index("</li>", block.index('<li class="takedown">'))]
    assert 'action="http://testserver/admin/gallery/delete"' in item
    assert 'name="photo_id" value="7"' in item and 'name="from" value="takedowns"' in item
    assert 'action="http://testserver/admin/photo-requests/handled"' in item
    assert 'name="request_id" value="4"' in item
    assert "Handled (1)" in block and "old ask" in block        # handled ones, folded
    assert html.index('id="takedowns"') < html.index('class="gal-grid"')  # at the top


@pytest.mark.parametrize("signed_in", [False, True], ids=["signed-out", "non-staff"])
def test_players_never_see_the_takedown_block(client, page_db, signed_in):
    gallery_db(page_db, staff=False)
    if signed_in:
        sign_in(client, DID)
    html = client.get("/gallery").text
    assert 'class="gal-grid"' in html                              # control: the gallery rendered
    assert 'id="takedowns"' not in html and "Takedown requests" not in html
    assert "my kid is in frame" not in html and "photo-requests/handled" not in html
    assert "203.0.113.7" not in html


def test_marking_handled_returns_to_the_photos_block(client, page_db):
    page_db.add("FROM lan_admins", [{"discord_id": DID, "label": "nein"}])
    page_db.add("SELECT id FROM lan_photo_removal_requests", {"id": 4})
    sign_in(client, DID)
    r = client.post("/admin/photo-requests/handled", data={"request_id": "4"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "http://testserver/gallery#takedowns"
    sql, params = page_db.writes[0]
    assert sql.startswith("UPDATE lan_photo_removal_requests SET status='handled'")
    assert params == (DID, 4)
    assert "AND status='pending'" in sql       # marking twice can't re-stamp the actor


def test_taking_down_from_the_block_returns_to_it(client, page_db):
    page_db.add("FROM lan_admins", [{"discord_id": DID, "label": "nein"}])
    page_db.add("SELECT stored_name, caption, uploaded_by FROM lan_photos", None)
    sign_in(client, DID)
    r = client.post("/admin/gallery/delete", data={"photo_id": "7", "from": "takedowns"},
                    follow_redirects=False)
    assert r.headers["location"] == "http://testserver/gallery#takedowns"
    r = client.post("/admin/gallery/delete", data={"photo_id": "7", "from": "elsewhere"},
                    follow_redirects=False)
    assert r.headers["location"] == "http://testserver/gallery"   # control: only that value


def test_marking_handled_is_staff_only(client, page_db):
    page_db.add("FROM lan_admins", [])
    sign_in(client, DID)
    r = client.post("/admin/photo-requests/handled", data={"request_id": "4"})
    assert r.status_code == 403
    assert page_db.writes == []


def test_demos_page_still_renders(client, page_db, monkeypatch):
    """The attach dropdown and match labels now come from app/demos.py."""
    page_db.add("FROM lan_admins", [])
    page_db.add("FROM lan_demos d", [{
        "id": 12, "alias": "nein", "team_id": 3, "team_name": "Price is Right",
        "schedule_id": 12, "bracket_mkey": None, "original_filename": "x.dem",
        "stored_name": "000012.zip", "size_bytes": 123456, "note": "R3",
        "uploaded_by": DID, "uploaded_ip": "203.0.113.7",
        "uploaded_at": datetime.datetime(2026, 8, 10, 18, 30),
    }])
    page_db.add("SELECT id, name FROM lan_teams", [{"id": 3, "name": "Price is Right"}])
    monkeypatch.setattr(sched, "get_matches", lambda *a: [
        {"id": 12, "round": 3, "team_a_id": 3, "team_b_id": 4, "a_name": "A", "b_name": "dicE"}])
    sign_in(client, DID)
    r = client.get("/demos")
    assert r.status_code == 200
    assert "Group R3: A v dicE" in r.text          # resolved match label
    assert "Group R3 vs dicE" in r.text            # the attach dropdown option
