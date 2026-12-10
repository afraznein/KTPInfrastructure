"""The calendar, the server count and the map pool come from the edition record,
not from the 2026 values the code once carried."""
import datetime
from dataclasses import replace

import pytest

from app import bracket, config, ics, mapskip, stations, terms, veto
from app import schedule as S

D = datetime.date


@pytest.fixture
def record(fake_db, monkeypatch):
    """Answers the edition-record read with whatever the test sets."""
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2027",
                                                    edition_name=""))
    row = {c: None for c in terms.EDITION_COLUMNS}
    fake_db.add("FROM lan_editions WHERE edition=%s", lambda p: dict(row))
    monkeypatch.setattr(ics, "_sat_round_times", lambda: {1: ("13:00", "14:00"), 2: ("14:00", "15:00")})
    monkeypatch.setattr(bracket, "sunday_timetable",
                        lambda n=None: [("12:00 PM – 3:00 PM", "Quarterfinals", "round")])
    return row


# ── the calendar ─────────────────────────────────────────────────────────
def test_with_no_dates_recorded_there_is_no_calendar(client, record):
    assert ics.schedule_feed() is None
    r = client.get("/schedule.ics")
    assert r.status_code == 404 and "20260801" not in r.text


def test_a_three_day_edition_gets_its_friday_and_its_own_name_and_venue(record):
    record.update(name="Philly 2027", starts_on=D(2027, 6, 11), ends_on=D(2027, 6, 13),
                  venue_name="Hall", venue_address="1 Main St")
    cal = ics.schedule_feed()
    assert "DTSTART;VALUE=DATE:20270611" in cal and "DTEND;VALUE=DATE:20270612" in cal
    assert "SUMMARY:WSDoD Philly 2027 — Friday" in cal
    assert "DTSTART:20270612T130000" in cal and "SUMMARY:Saturday — Round 1 (group)" in cal
    assert "DTSTART:20270613T120000" in cal and "SUMMARY:Sunday — Quarterfinals" in cal
    assert "LOCATION:Hall\\, 1 Main St" in cal
    assert "X-WR-CALNAME:WSDoD Philly 2027 — Schedule" in cal
    assert "UID:philly-2027-sat-r1@wsdod-lan" in cal
    for stale in ("20260801", "20260802", "LAN 2026", "TAP", "Philadelphia"):
        assert stale not in cal


def test_a_two_day_edition_has_no_extra_day_and_no_venue_is_no_location(record):
    record.update(name="Philly 2027", starts_on=D(2027, 8, 7), ends_on=D(2027, 8, 8))
    cal = ics.schedule_feed()
    assert "VALUE=DATE" not in cal and "LOCATION" not in cal
    assert "DTSTART:20270807T130000" in cal and "DTSTART:20270808T120000" in cal


def test_the_route_serves_the_dated_calendar_under_the_editions_name(client, record):
    record.update(starts_on=D(2027, 8, 7), ends_on=D(2027, 8, 8))
    r = client.get("/schedule.ics")
    assert r.status_code == 200 and "20270807" in r.text
    assert "wsdod-philly-2027.ics" in r.headers["content-disposition"]


def test_a_subscribed_calendar_is_told_to_refresh(record, fake_db):
    """A calendar app subscribed to the feed re-reads it, so pairings and times reach it."""
    record.update(starts_on=D(2027, 8, 7), ends_on=D(2027, 8, 8))
    fake_db.add("FROM lan_settings WHERE k=%s", None)  # nothing published: the team's feed is empty
    for cal in (ics.schedule_feed(), ics.team_feed(1, "Team")):
        head = cal.split("BEGIN:VEVENT", 1)[0]
        assert "REFRESH-INTERVAL;VALUE=DURATION:PT1H\r\n" in head and "X-PUBLISHED-TTL:PT1H\r\n" in head


def test_the_feeds_are_offered_as_subscriptions():
    from app.templating import webcal
    assert webcal("https://dodworldseries.com/team/7.ics") == "webcal://dodworldseries.com/team/7.ics"
    assert webcal("http://testserver/schedule.ics") == "webcal://testserver/schedule.ics"
    assert webcal("/schedule.ics") == "/schedule.ics"


# ── servers ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("servers,cap", [(None, 9), (5, 5), (40, 9)])
def test_matches_at_once_follow_the_editions_servers_capped_by_pcs(record, servers, cap):
    record["server_count"] = servers
    assert stations.capacity() == cap


def test_the_live_group_plan_never_books_more_matches_than_servers(record, monkeypatch):
    record["server_count"] = 5
    monkeypatch.setattr(S, "active_schedule", lambda n=None: S.schedule_for(12))
    per_slot = {}
    for slot in S.slot_plan().values():
        per_slot[slot] = per_slot.get(slot, 0) + 1
    assert max(per_slot.values()) == 5


# ── the map pool ─────────────────────────────────────────────────────────
def test_with_no_pool_recorded_the_2026_list_stands(record):
    assert S.map_pool() == S.COMP_MAPS
    assert veto.pool_maps() == S.COMP_MAPS and mapskip.pool_maps() == S.COMP_MAPS


def test_the_editions_pool_replaces_it_in_order_without_the_dod_prefix(record):
    record["map_pool"] = "dod_flash,dod_anzio,caen2"
    assert S.map_pool() == ["flash", "anzio", "caen2"]
    assert veto.pool_maps() == ["flash", "anzio", "caen2"]
    assert mapskip.pool_maps() == ["flash", "anzio", "caen2"]


def test_an_unreadable_record_keeps_every_reader_working(fake_db):
    def boom(_p):
        raise RuntimeError("down")
    fake_db.add("FROM lan_editions WHERE edition=%s", boom)
    assert S.map_pool() == S.COMP_MAPS and stations.capacity() == 9
