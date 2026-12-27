"""The weekend's largest staff decisions each leave an admin_audit row."""
import pytest

from app import admin_audit, bracket, db, mapskip, seeding, veto
from app import schedule as sched
from conftest import sign_in

ME = 218890328273321984


def _writes_own_row(action):
    def stub(*args, **kwargs):
        req = next(a for a in (*args, *kwargs.values()) if hasattr(a, "session"))
        db.execute(*admin_audit.stmt_request(req, action, "x"))
    return stub


@pytest.fixture
def staff(client, fake_db, monkeypatch):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": ME, "label": "nein"}])
    fake_db.add("FROM lan_players p", None)
    fake_db.add("SELECT v FROM lan_settings", {"v": "0"})
    fake_db.add("FROM lan_settings", None)
    fake_db.add("SELECT 1 FROM lan_bracket", {"1": 1})
    fake_db.add("FROM lan_bracket b", None)
    fake_db.add("FROM lan_schedule m", {"round": 1, "team_a_id": 1, "team_b_id": 2,
                                       "a_name": "Alpha", "b_name": "Bravo", "id": 4})
    fake_db.add("SELECT label, connect, status FROM lan_stations", {"label": "S1", "connect": "c",
                                                                    "status": "idle"})
    fake_db.add("SELECT id FROM lan_stations", None)
    fake_db.add("SELECT COUNT(*) AS n FROM lan_teams", {"n": 2})
    for mod, fn in ((sched, "set_station"), (sched, "set_round_map"), (bracket, "set_station")):
        monkeypatch.setattr(mod, fn, lambda *a, **k: None)
    # These write their own row in the transaction that makes the change
    # (test_staff_acts_log_in_their_transaction.py); here only the route's half.
    for mod, fn, action in ((seeding, "compute_and_store", "seeds_compute"),
                            (mapskip, "compute_and_store", "mappoll_compute"),
                            (sched, "materialize_matches", "schedule_generate"),
                            (bracket, "generate_bracket", "bracket_generate"),
                            (bracket, "regenerate_bracket", "bracket_regenerate"),
                            (veto, "reset", "veto_reset")):
        monkeypatch.setattr(mod, fn, _writes_own_row(action))
    sign_in(client, ME)
    return client


def audits(fake_db):
    return [p for sql, p in fake_db.writes if sql.startswith("INSERT INTO lan_admin_audit")]


CASES = [
    ("/admin/poll/open", {}, "poll_open"),
    ("/admin/poll/close", {}, "poll_close"),
    ("/admin/poll/compute", {}, "seeds_compute"),
    ("/admin/mappoll/open", {}, "mappoll_open"),
    ("/admin/mappoll/close", {}, "mappoll_close"),
    ("/admin/mappoll/compute", {}, "mappoll_compute"),
    ("/admin/schedule/generate", {}, "schedule_generate"),
    ("/admin/schedule/station", {"match_id": "4", "station": ""}, "schedule_station"),
    ("/admin/schedule/round-map", {"round": "2", "map": "dod_anzio"}, "schedule_round_map"),
    ("/admin/bracket/generate", {}, "bracket_generate"),
    ("/admin/bracket/regenerate", {}, "bracket_regenerate"),
    ("/admin/bracket/station", {"mkey": "QF1", "station": ""}, "bracket_station"),
    ("/admin/veto/QF1/reset", {}, "veto_reset"),
    ("/admin/placements/set", {"place_1": "3", "confirmed": "1"}, "placements_set"),
    ("/admin/placements/set", {"clear": "1"}, "placements_clear"),
    ("/admin/checkin/reset", {}, "checkin_reset"),
    ("/admin/station/add", {"label": "S9", "connect": "x"}, "station_add"),
    ("/admin/station/edit", {"station_id": "1", "label": "S1", "status": "live"}, "station_edit"),
    ("/admin/awards/add", {"title": "MVP"}, "award_add"),
]


@pytest.mark.parametrize("path,data,action", CASES, ids=[c[2] for c in CASES])
def test_each_staff_action_writes_one_audit_row(staff, fake_db, path, data, action, monkeypatch):
    if action == "seeds_compute":  # Lock seeds is refused once matches exist
        monkeypatch.setattr(sched, "matches_exist", lambda: False)
    r = staff.post(path, data=data, follow_redirects=False)
    assert r.status_code == 303, r.text
    rows = audits(fake_db)
    assert len(rows) == 1 and rows[0][2] == action
    assert rows[0][0] == ME


def test_a_setting_and_its_record_are_one_transaction(staff, fake_db):
    staff.post("/admin/poll/open", follow_redirects=False)
    assert len(fake_db.txns) == 1
    assert fake_db.txns[0][0].startswith("INSERT INTO lan_settings")
    assert fake_db.txns[0][1].startswith("INSERT INTO lan_admin_audit")


def test_the_station_password_stays_out_of_the_audit_log(staff, fake_db):
    staff.post("/admin/station/edit", data={"station_id": "1", "label": "S1",
                                            "password": "hunter2"}, follow_redirects=False)
    [row] = audits(fake_db)
    assert "hunter2" not in repr(row)


def test_editing_a_missing_station_records_nothing(staff, fake_db):
    fake_db.rules.insert(0, ("SELECT label, connect, status FROM lan_stations", None))
    staff.post("/admin/station/edit", data={"station_id": "9", "label": "S"},
               follow_redirects=False)
    assert audits(fake_db) == []
