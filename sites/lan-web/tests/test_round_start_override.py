"""Staff move one group round's start on /schedule: the round's time, its match
times and the timetable row follow, other rounds stay, and the move is logged."""
import json

import pytest

from app import schedule as sched
from app.config import edition
from conftest import sign_in

ME = 111111111111111111  # a fake snowflake; this repo is public
PLAN = sched.match_slots(sched.SCHEDULE_10, 5)


@pytest.fixture
def starts(monkeypatch):
    """The stored overrides, read through the real round_starts()."""
    store = {}
    from app import seeding
    monkeypatch.setattr(seeding, "get_setting",
                        lambda key, default=None, ed=None: store.get(key, default))
    return store


def test_a_moved_round_keeps_its_length_and_the_others_stay(starts):
    starts[sched.round_starts_key()] = json.dumps({"3": 15 * 60 + 30})
    rt = sched.round_times(plan=PLAN)
    assert rt[3] == "3:30 PM – 4:30 PM"
    assert rt[2] == "2:00 PM – 3:00 PM" and rt[4] == "6:00 PM – 7:00 PM"
    assert sched.round_times(plan=PLAN, moved=False)[3] == "3:00 PM – 4:00 PM"


def test_a_what_if_field_ignores_the_live_override(starts):
    starts[sched.round_starts_key()] = json.dumps({"1": 9 * 60})
    assert sched.round_times(10)[1] == "1:00 PM – 2:00 PM"


def test_match_times_and_the_timetable_follow_the_round(starts):
    starts[sched.round_starts_key()] = json.dumps({"2": 14 * 60 + 15})
    st, rt = sched.slot_times(plan=PLAN), sched.round_times(plan=PLAN)
    a, b = sched.SCHEDULE_10[1][0]
    assert sched.match_time(PLAN, st, rt, 2, a, b) == "2:15 PM – 3:15 PM"
    a, b = sched.SCHEDULE_10[0][0]
    assert sched.match_time(PLAN, st, rt, 1, a, b) == "1:00 PM – 2:00 PM"
    rows = {label: time for time, label, _k in sched.display_timetable(PLAN)}
    assert rows["Round 2 (moved)"] == "2:15 PM – 3:15 PM" and rows["Round 3"] == "3:00 PM – 4:00 PM"
    # The slot table itself is untouched, so nothing is shifted twice.
    assert sched.slot_times(plan=PLAN)[2] == "2:00 PM – 3:00 PM"


def test_an_unreadable_override_reads_as_none(starts):
    starts[sched.round_starts_key()] = "not json"
    assert sched.round_times(plan=PLAN) == sched.round_times(plan=PLAN, moved=False)


@pytest.mark.parametrize("text,want", [("13:30", 810), ("1:30 PM", 810), ("1:30pm", 810),
                                       ("12:05 AM", 5), ("12:00 PM", 720), ("24:00", None),
                                       ("13:30 PM", None), ("1:60", None), ("soon", None)])
def test_parse_clock(text, want):
    assert sched.parse_clock(text) == want


# ── the route ────────────────────────────────────────────────────────────
@pytest.fixture
def staff(client, fake_db, starts, monkeypatch):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": ME, "label": "nein"}])
    fake_db.add("FROM lan_players p", None)
    monkeypatch.setattr(sched, "slot_plan", lambda n=None: PLAN if n is None else
                        sched.match_slots(sched.schedule_for(n), 9))
    real = fake_db.execute

    def execute(sql, params=None):
        if sql.startswith("INSERT INTO lan_settings"):
            starts[params[0]] = params[1]
        return real(sql, params)
    monkeypatch.setattr("app.db.execute", execute)
    sign_in(client, ME)
    return client


def _audits(fake_db):
    return [p for sql, p in fake_db.writes if sql.startswith("INSERT INTO lan_admin_audit")]


def _result(client):
    from conftest import session_of
    return session_of(client).get("schedule_result")


def _post(c, **data):
    return c.post("/admin/schedule/round-time", data=data, follow_redirects=False)


def test_staff_move_a_round_and_put_it_back(staff, fake_db, starts):
    r = _post(staff, round="3", start="15:30")
    assert r.status_code == 303 and r.headers["location"].endswith("/schedule#round-3")
    assert json.loads(starts[f"round_starts:{edition()}"]) == {"3": 930}
    assert _result(staff)["ok"] and "Round 3 now runs 3:30 PM – 4:30 PM" in _result(staff)["text"]
    assert len(fake_db.txns) == 1 and fake_db.txns[0][1].startswith("INSERT INTO lan_admin_audit")
    _post(staff, round="3", start="")
    assert json.loads(starts[f"round_starts:{edition()}"]) == {}
    rows = _audits(fake_db)
    assert [(p[2], p[3], p[4], p[5]) for p in rows] == [
        ("schedule_round_time", "round:3", "3:00 PM – 4:00 PM", "3:30 PM – 4:30 PM"),
        ("schedule_round_time", "round:3", "3:30 PM – 4:30 PM", "3:00 PM – 4:00 PM")]


@pytest.mark.parametrize("data,why", [
    ({"round": "9", "start": "15:30"}, "There is no Round 9"),
    ({"round": "3", "start": "half three"}, "is not a time"),
    ({"round": "3", "start": ""}, "already runs at its timetable time"),
    ({"round": "3", "start": "3:00 PM"}, "already runs at its timetable time"),
])
def test_refusals_change_nothing_and_say_why(staff, fake_db, starts, data, why):
    _post(staff, **data)
    assert starts == {} and _audits(fake_db) == []
    assert not _result(staff)["ok"] and why in _result(staff)["text"]


def test_setting_the_same_start_twice_is_refused(staff, fake_db, starts):
    _post(staff, round="2", start="14:15")
    _post(staff, round="2", start="2:15 PM")
    assert len(_audits(fake_db)) == 1 and "already starts at that time" in _result(staff)["text"]


def test_only_staff_may_move_a_round(client, fake_db, starts):
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    fake_db.add("FROM lan_players p", None)
    sign_in(client, 486227681885683721)
    assert _post(client, round="3", start="15:30").status_code == 403
    assert starts == {} and _audits(fake_db) == []
