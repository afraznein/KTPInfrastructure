"""The Servers page is the list matches are given servers from: a listed server
can be given, one that is down or gone cannot, and its matches are named."""
import re

import pytest

from app import servers, stations
from app import schedule as sched
from test_event_tables_per_edition import NEW, lite, running  # noqa: F401  (fixtures)
from test_round_servers import calls, give, held  # noqa: F401  (fixture)
from test_watch_match_under_way import FRI, weekend  # noqa: F401  (fixture)


def add(w, *numbers, status="idle"):
    return {n: w.lite.insert("lan_stations", edition=NEW, label=f"Server {n}", status=status, sort_order=n)
            for n in numbers}


def set_status(w, sid, n, status):
    return w.post("/admin/station/edit", station_id=str(sid), label=f"Server {n}", status=status, sort_order=str(n))


def offered(w, match):
    row = w.client.get("/schedule").text.split(f'id="match-{match["id"]}"')[1].split("</select>")[0]
    return re.findall(r'<option value="\d+"[^>]*>([^<]+)<', row)


def test_until_a_server_is_listed_the_edition_count_is_used(weekend, calls):  # noqa: F811
    assert offered(weekend, weekend.match(1)) == [f"Server {n}" for n in range(1, 8)]
    give(weekend, 1)
    assert held(1) == [1, 2, 3, 4, 5, 6, 7]


def test_an_eighth_listed_server_can_be_given(weekend, calls):  # noqa: F811
    w = weekend
    add(w, *range(1, 9))
    w.server(w.match(1), 8)
    assert held(1)[0] == 8 and "Server 8" in offered(w, w.match(1))


def test_a_down_server_is_not_offered_given_or_accepted(weekend, calls):  # noqa: F811
    w = weekend
    ids = add(w, *range(1, 9))
    set_status(w, ids[3], 3, "down")
    assert "Server 3" not in offered(w, w.match(1))
    give(w, 1)
    assert held(1) == [1, 2, 4, 5, 6, 7, 8]
    r = w.client.post("/admin/schedule/station", data={"match_id": str(w.match(1)["id"]), "station": "3"})
    assert r.status_code == 400 and "marked down" in r.text


def test_a_down_server_does_not_move_the_timetable(weekend):  # noqa: F811
    before = sched.slot_plan()
    ids = add(weekend, 1, 2)
    set_status(weekend, ids[1], 1, "down")
    assert sched.slot_plan() == before


def test_marking_a_server_down_names_its_matches_until_they_are_moved(weekend, calls):  # noqa: F811
    w = weekend.at(FRI, "18:50")
    ids = add(w, *range(1, 9))
    give(w, 1)
    m = w.match(1, 1)
    set_status(w, ids[2], 2, "down")
    page = w.client.get("/stations").text
    assert f"{m['a_name']} v {m['b_name']}" in page and "need another server" in page
    assert offered(w, m)[1] == "Server 2 (down)"                  # what it holds still shows
    assert [x["anchor"] for x in servers.stranded()] == [f"match-{m['id']}"]
    w.server(m, 8)
    assert servers.stranded() == []


def test_deleting_a_server_with_a_match_on_it_asks_first(weekend, calls):  # noqa: F811
    w = weekend
    ids = add(w, 1, 2)
    m = w.match(1)
    w.server(m, 2)
    r = w.client.post("/admin/station/delete", data={"station_id": str(ids[2])}, follow_redirects=False)
    assert r.status_code == 409 and m["a_name"] in r.text and len(stations.get_stations()) == 2
    w.post("/admin/station/delete", station_id=str(ids[1]))        # nothing on it: no question
    w.post("/admin/station/delete", station_id=str(ids[2]), confirmed="1")
    assert stations.get_stations() == []


def test_players_see_a_down_server_as_out_of_use(weekend):  # noqa: F811
    add(weekend, 4, status="down")
    weekend.client.cookies.clear()
    page = weekend.client.get("/stations").text
    assert "Out of use" in page and "need another server" not in page


@pytest.mark.parametrize("label,number", [("Server 4", 4), ("Stage", 1)])
def test_a_row_is_known_by_the_number_matches_use(weekend, label, number):  # noqa: F811
    weekend.lite.insert("lan_stations", edition=NEW, label=label, status="idle", sort_order=1)
    assert stations.Choices().usable == [number]
