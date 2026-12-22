"""The /schedule timetable follows the calendar: rows sit under the date they start
on, a night that runs past midnight keeps its times and dates everywhere, and a
round due another day is not marked as on now. Ids here are synthetic."""
import datetime
import json
import re
from dataclasses import replace

import pytest

from app import bracket, common, config, event_format, ics, next_match, seeding, team_matches, weekend
from app import schedule as S
from test_lan_2027_format import DAYS, FRI, KEY, SAT, SUN, ed, published, staff  # noqa: F401  (fixtures)

MON = SUN + datetime.timedelta(1)


def _event(cal, uid):
    m = re.search(rf"UID:{re.escape(uid)}@wsdod-lan\r\n.*?DTSTART:(\S+)\r\nDTEND:(\S+)\r\nSUMMARY:([^\r]+)", cal, re.S)
    return m.groups()


def _by_date(plan=None):
    return {d: [(t, lab) for t, lab, _k in rows] for d, rows in S.timetable_days(plan or S.slot_plan())}


# ── rows by date ─────────────────────────────────────────────────────────
@pytest.fixture
def late_friday(ed):
    """Friday's first round starts at 11 PM, so round 1 crosses midnight and round 2 starts after it."""
    ed[KEY] = json.dumps({"day_starts": {"-1": 23 * 60}})
    return ed


def test_a_round_past_midnight_sits_under_the_date_it_starts_on(late_friday):
    days = _by_date()
    assert list(days) == [FRI, SAT]
    assert ("11:00 PM – 12:15 AM", "Round 1") in days[FRI]
    assert not any(lab == "Round 2" for _t, lab in days[FRI])
    assert days[SAT][0] == ("12:15 AM – 1:30 AM", "Round 2")


def test_a_moved_round_is_listed_in_time_order(ed):
    ed[S.round_starts_key()] = json.dumps({"7": 22 * 60 + 45})
    labels = [lab for _t, lab in _by_date()[SAT]]
    assert labels[-2:] == ["Playoffs: Play-in (BO3)", "Round 7 (moved)"]


@pytest.mark.parametrize("start,label", [(23 * 60 + 30, "11:30 PM – 12:45 AM"), (30, "12:30 AM – 1:45 AM")])
def test_moving_a_round_that_crosses_midnight_keeps_its_length(late_friday, start, label):
    late_friday[S.round_starts_key()] = json.dumps({"1": start})
    assert S.round_times(plan=S.slot_plan())[1] == label


def test_a_single_day_edition_keeps_one_dated_table(ed, monkeypatch):
    """The 2026 shape: an edition with no format of its own, two days, all rounds on the first."""
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2026"))
    sat, sun = datetime.date(2026, 8, 1), datetime.date(2026, 8, 2)
    monkeypatch.setattr(ics, "days", lambda: ics.Days("philly-2026", "x", "", sat, sun, ()))
    plan = S.match_slots(S.SCHEDULE_10, 5)
    assert S.timetable_days(plan) == [(sat, S.SATURDAY_TIMETABLE)]
    monkeypatch.setattr(ics, "days", lambda: None)
    assert S.timetable_days(plan) == [(None, S.SATURDAY_TIMETABLE)]


def test_a_friday_round_moves_day_in_an_edition_with_no_format(ed, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2026"))
    monkeypatch.setattr(S, "edition", lambda: "philly-2026")
    assert event_format.for_edition() is event_format.DEFAULT
    ed[S.round_days_key()] = json.dumps({"1": {"off": -1, "wd": 4}})
    ed[S.round_starts_key()] = json.dumps({"1": 19 * 60})
    days = _by_date(S.match_slots(S.SCHEDULE_10, 5))
    assert days[FRI] == [("7:00 PM – 8:00 PM", "Round 1 (moved)")]
    assert "Round 1 (moved)" not in [lab for _t, lab in days[SAT]] and len(days[SAT]) == len(S.SATURDAY_TIMETABLE) - 1


# ── the same dates on team pages, the next match and the calendars ───────
def test_team_page_and_next_match_give_the_date_after_midnight(late_friday, published, monkeypatch):
    for m in published:
        m["status"] = "pending"
    groups = {g["label"]: g for g in team_matches.for_team(103)["group"]}
    assert groups["Round 1"]["day"] == FRI and groups["Round 2"]["day"] == SAT
    for m in published:
        m["status"] = "final" if m["round"] == 1 else "pending"
    monkeypatch.setattr(S, "results_locked", lambda: False)
    nm = next_match.for_ident({"team_id": 103, "is_captain": False})
    assert (nm["label"], nm["day"]) == ("Round 2", "Saturday") and nm["time"].startswith("12:15 AM")


def test_calendars_carry_a_night_into_the_next_date(late_friday, published):
    cal = ics.schedule_feed()
    assert _event(cal, "philly-2027-sat-r1") == ("20270716T230000", "20270717T001500", "Friday — Round 1 (group)")
    assert _event(cal, "philly-2027-sat-r2") == ("20270717T001500", "20270717T013000", "Saturday — Round 2 (group)")
    team = ics.team_feed(103, "Team 3")
    assert _event(team, "philly-2027-team103-sat-r1")[:2] == ("20270716T230000", "20270717T001500")
    assert _event(team, "philly-2027-team103-sat-r2")[:2] == ("20270717T001500", "20270717T013000")


def test_a_final_past_midnight_is_on_the_next_date(ed, monkeypatch):
    monkeypatch.setattr(bracket, "match_time", lambda mkey: "12:30 AM")
    assert bracket.match_day("F", DAYS) == MON
    monkeypatch.setattr(bracket, "team_bracket", lambda team_id: [
        {"mkey": "F", "label": "Final", "time": "10:00 PM", "best_of": 3, "opponent": "Team 2"}])
    out = []
    ics._sun_events(out, DAYS, 101, "Team 1")
    assert "DTSTART:20270718T220000" in out and "DTEND:20270719T010000" in out


# ── now and next ─────────────────────────────────────────────────────────
def _rounds(*statuses):
    return [{"round": r, "status": s, "id": r} for r, s in enumerate(statuses, 1)]


DATES = {1: FRI, 2: FRI, 3: SAT, 4: SAT}


def test_saturdays_first_round_is_next_not_now_on_friday_night():
    ms = _rounds("final", "final", "pending", "pending")
    assert weekend.round_states(ms, FRI, today=FRI, dates=DATES) == {1: "done", 2: "done", 3: "next", 4: ""}
    assert weekend.round_states(ms, FRI, today=SAT, dates=DATES) == {1: "done", 2: "done", 3: "now", 4: "next"}


def test_a_round_started_early_is_on_now():
    ms = _rounds("final", "final", "live", "pending")
    assert weekend.round_states(ms, FRI, today=FRI, dates=DATES)[3] == "now"


def test_overnight_the_group_stage_is_still_the_current_stage(ed, published, monkeypatch):
    from app import event_field, registration
    monkeypatch.setattr(event_field, "schedule_drawn", lambda: True)
    monkeypatch.setattr(registration, "is_open", lambda: False)
    monkeypatch.setattr(weekend, "_final", lambda is_admin: (False, None))
    monkeypatch.setattr(weekend, "_today", lambda now=None: FRI)
    for m in published:
        m["status"] = "final" if m["round"] <= 2 else "pending"
    group = weekend.stages(False)[2]
    assert (group["state"], group["note"]) == ("now", "round 3 of 7 next")


def test_the_event_day_follows_the_venues_zone_and_runs_past_midnight(monkeypatch):
    import zoneinfo
    monkeypatch.setattr(common, "event_tz", lambda name=None: zoneinfo.ZoneInfo("America/Denver"))
    utc = datetime.timezone.utc
    assert weekend._today(datetime.datetime(2027, 7, 17, 7, 30, tzinfo=utc)) == FRI   # 1:30 AM Saturday
    assert weekend._today(datetime.datetime(2027, 7, 17, 13, 0, tzinfo=utc)) == SAT   # 7 AM Saturday


# ── the page ─────────────────────────────────────────────────────────────
def _empty(fake_db, monkeypatch):
    monkeypatch.setattr(S, "get_matches", lambda ed=None: [])
    monkeypatch.setattr(S, "seed_map", lambda scheduled=True: {})
    fake_db.add("FROM lan_teams", []).add("FROM lan_schedule", []).add("FROM lan_bracket", [])


def test_the_page_dates_each_table_and_names_the_venues_zone(late_friday, staff, fake_db, monkeypatch):
    import zoneinfo
    monkeypatch.setattr(common, "event_tz", lambda name=None: zoneinfo.ZoneInfo("America/Denver"))
    _empty(fake_db, monkeypatch)
    page = staff.get("/schedule").text
    times = page[page.index('id="sched-times"'):]
    assert "Friday 16 July</time>" in times and "Saturday 17 July</time>" in times
    assert "Venue time (MDT)." in times and "Sunday 18 July: playoffs" in times
    assert "Round 1, Friday, 11:00 PM" in page and "Round 2, Saturday, 12:15 AM" in page
    # At phone width a table without cells-wrap scrolls sideways and hides its labels.
    assert times.count('<table class="table cells-wrap">') == times.count("<table") == 2
    # The staff picker keeps the event day the round was put on, not the date it runs into.
    form = page[page.index('aria-label="Day for round 2"'):].split("</select>", 1)[0]
    assert '<option value="2027-07-16" selected>' in form and form.count("selected") == 1


def test_an_unpublished_schedule_stays_hidden_from_the_public(ed, published, client, fake_db, monkeypatch):
    (fake_db.add("FROM lan_admins ORDER BY added_at", []).add("FROM lan_settings", None)
     .add("FROM lan_teams", []).add("FROM lan_schedule", []).add("FROM lan_bracket", []))
    monkeypatch.setattr(seeding, "is_published", lambda flag: False)
    page = client.get("/schedule").text
    assert "The group schedule is being finalised by staff" in page
    assert 'id="match-' not in page and "Team 3" not in page
    monkeypatch.setattr(seeding, "is_published", lambda flag: True)
    page = client.get("/schedule").text
    assert 'id="match-1"' in page and "Team 3" in page
