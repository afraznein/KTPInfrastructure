"""Philly 2027 on seven game servers and fourteen teams: every group round fits one
slot, staff can put a match on any of the seven, and each server has its own feed."""
from collections import Counter

import pytest

from app import bracket, db, servers, stations, terms
from app import schedule as S
from conftest import sign_in
from test_lan_2027_format import ed  # noqa: F401  (fixture)

STAFF = 900000000000000003
CAPACITY, SEAT_CAPACITY = stations.capacity, stations.seat_capacity


@pytest.fixture
def box(ed, fake_db, monkeypatch):  # noqa: F811
    """The 2027 edition, its server count settable and read through the real cap."""
    row = {**{c: None for c in terms.EDITION_COLUMNS}, "server_count": 7}
    fake_db.add("FROM lan_editions WHERE edition=%s", lambda p: dict(row))
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "staff"}])
    fake_db.add("FROM lan_schedule m JOIN lan_teams", None)
    monkeypatch.setattr(stations, "capacity", CAPACITY)
    monkeypatch.setattr(stations, "seat_capacity", SEAT_CAPACITY)
    monkeypatch.setattr(stations, "venue_pcs", lambda: 90)
    return row


def test_every_group_round_of_fourteen_teams_fits_one_slot(box):
    plan = S.slot_plan()
    assert all(slot == rnd for (rnd, _a, _b), slot in plan.items())
    assert set(Counter(plan.values()).values()) == {7} and len(plan) == 7 * S.group_rounds(14)


def test_five_servers_would_spill_a_round(box):
    box["server_count"] = 5
    plan = S.slot_plan()
    assert max(Counter(plan.values()).values()) == 5
    assert any(slot != rnd for (rnd, _a, _b), slot in plan.items())


def test_the_bracket_never_needs_an_eighth_server(box):
    layout = bracket.layout_for(14, stations.capacity())
    assert len(layout["matches"]) > 7 and bracket.peak_matches(layout) <= 7


@pytest.mark.parametrize("station,stored", [("7", 7), ("6", 6)])
def test_staff_can_put_a_match_on_the_last_servers(client, box, monkeypatch, station, stored):
    seen = []
    match = {"round": 1, "team_a_id": 1, "team_b_id": 2, "a_name": "Alpha", "b_name": "Bravo"}
    real = db.query_one
    monkeypatch.setattr(db, "query_one", lambda sql, params=None: dict(match)
                        if sql.startswith("SELECT m.round, m.team_a_id") else real(sql, params))
    monkeypatch.setattr(servers, "call", lambda *a: None)
    monkeypatch.setattr(S, "set_station", lambda mid, st: seen.append((mid, st)))
    sign_in(client, STAFF)
    r = client.post("/admin/schedule/station", data={"match_id": "1", "station": station},
                    follow_redirects=False)
    assert r.status_code == 303 and seen == [(1, stored)]


def test_there_is_no_eighth_server_to_pick(client, box, monkeypatch):
    seen = []
    monkeypatch.setattr(S, "set_station", lambda mid, st: seen.append(st))
    sign_in(client, STAFF)
    r = client.post("/admin/schedule/station", data={"match_id": "1", "station": "8"}, follow_redirects=False)
    # refused, not read as "no server": that would take the match off the one it has
    assert r.status_code == 400 and seen == []


def test_the_form_takes_seven_and_each_server_gets_its_own_feed(box):
    from app.routes import public
    values, errors = terms.parse_edition({"server_count": "7"}, None)
    assert not errors and values["server_count"] == 7
    box["server_count"] = values["server_count"]
    feeds = public.watch_feeds()
    assert [f["name"] for f in feeds] == [f"KTP LAN {i}" for i in range(1, 8)]
    assert [int(f["connect"].rsplit(":", 1)[1]) for f in feeds] == list(range(28020, 28027))
