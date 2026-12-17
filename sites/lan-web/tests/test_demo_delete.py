"""Staff take a demo down the way they take a photo down: the file goes from
disk, the row goes, and the staff log keeps what it was and who posted it."""
import datetime
from dataclasses import replace

import pytest

from app.config import settings
from app.routes import demo_routes
from conftest import sign_in
from test_admin_photo_requests import page_db  # noqa: F401  (fixture)
from test_mutation_audit_sweep import JUNK, ME, one_audit, post, staff, staff_db  # noqa: F401  (fixtures)

ROW = {"stored_name": "000009.zip", "original_filename": "anzio_r3.dem", "alias": "rifle",
       "uploaded_by": ME}


@pytest.fixture
def demo_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_routes, "settings", replace(settings, demo_dir=str(tmp_path)))
    (tmp_path / "000009.zip").write_bytes(b"PK")
    (tmp_path / "000010.zip").write_bytes(b"PK")
    return tmp_path


def test_staff_delete_a_demo_file_and_row_with_a_record(staff, staff_db, demo_dir):
    staff_db.add("FROM lan_demos WHERE id=%s", ROW)
    r = post(staff, "/admin/demos/delete", demo_id="9")
    assert r.status_code == 303 and r.headers["location"] == "http://testserver/demos"
    assert not (demo_dir / "000009.zip").exists()
    assert (demo_dir / "000010.zip").exists()                       # control: only that one
    _, _, action, target, old, new = one_audit(staff_db)
    assert (action, target, new) == ("demo_delete", "demo:9", None)
    assert "anzio_r3.dem" in old and "rifle" in old and str(ME) in old
    assert len(staff_db.txns) == 1 and staff_db.txns[0][0] == "DELETE FROM lan_demos WHERE id=%s"


def test_a_demo_that_is_gone_writes_nothing(staff, staff_db, demo_dir):
    staff_db.add("FROM lan_demos WHERE id=%s", None)
    assert post(staff, "/admin/demos/delete", demo_id="9").status_code == 303
    assert staff_db.writes == []


@pytest.mark.parametrize("bad", JUNK)
def test_a_junk_demo_id_is_a_400(staff, staff_db, demo_dir, bad):
    assert post(staff, "/admin/demos/delete", demo_id=bad).status_code == 400
    assert staff_db.writes == []


def test_deleting_a_demo_is_staff_only(client, staff_db, demo_dir):
    staff_db.admins = []
    staff_db.add("FROM lan_demos WHERE id=%s", ROW)
    sign_in(client, ME)
    assert client.post("/admin/demos/delete", data={"demo_id": "9"},
                       follow_redirects=False).status_code == 403
    assert staff_db.writes == [] and (demo_dir / "000009.zip").exists()


@pytest.mark.parametrize("is_staff", [True, False])
def test_the_demos_page_offers_delete_to_staff_only(client, page_db, is_staff):
    from test_admin_photo_requests import DID
    page_db.add("FROM lan_admins", [{"discord_id": DID, "label": "x"}] if is_staff else [])
    page_db.add("FROM lan_demos d", [{
        "id": 12, "alias": "nein", "team_id": 3, "team_name": "T", "schedule_id": None,
        "bracket_mkey": None, "category": "match", "original_filename": "x.dem",
        "stored_name": "000012.zip", "size_bytes": 1, "note": None, "uploaded_by": DID,
        "uploaded_ip": None, "uploaded_at": datetime.datetime(2027, 8, 10, 18, 30)}])
    page_db.add("SELECT id, name FROM lan_teams", [{"id": 3, "name": "T"}])
    sign_in(client, DID)
    page = client.get("/demos")
    assert page.status_code == 200 and "x.dem" in page.text            # control: the row rendered
    assert ('action="http://testserver/admin/demos/delete"' in page.text) is is_staff
