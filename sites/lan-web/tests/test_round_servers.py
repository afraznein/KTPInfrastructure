"""A round gets its servers in one press, no server holds two matches at once,
and one match can still be moved, all through the real staff pages."""
import pytest

from app import bracket, notify, on_now, servers, stations
from app import schedule as sched
from test_event_tables_per_edition import lite, running  # noqa: F401  (fixtures)
from test_watch_match_under_way import FRI, SAT, weekend  # noqa: F401  (fixture)


@pytest.fixture
def calls(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "notify_captains", lambda ids, text: sent.append((tuple(ids), text)))
    return sent


def held(rnd):
    return [m["station"] for m in sched.get_matches() if m["round"] == rnd]


def give(w, rnd):
    return w.post("/admin/schedule/round-servers", round=str(rnd))


def play_groups(w):
    for m in sched.get_matches():
        w.result(m, *((5, 2) if m["team_a_id"] < m["team_b_id"] else (2, 5)))
    return w


def test_one_press_gives_seven_matches_seven_servers_and_calls_everyone(weekend, calls):  # noqa: F811
    w = weekend
    assert "Give this round its servers" in w.client.get("/schedule").text
    give(w.at(FRI, "18:50"), 1)
    assert held(1) == [1, 2, 3, 4, 5, 6, 7] and held(2) == [None] * 7
    assert len({t for ids, _ in calls for t in ids}) == 14 and len(calls) == 7
    log = w.lite.conn.execute("SELECT target, new_value FROM lan_admin_audit "
                              "WHERE action='schedule_station' ORDER BY id").fetchall()
    assert [r["new_value"] for r in log] == [str(n) for n in range(1, 8)]
    assert w.at(FRI, "19:05").on() == {n: "Round 1" for n in range(1, 8)}
    give(w, 1)                                               # pressing again calls nobody twice
    assert len(calls) == 7 and "already has one" in w.client.get("/schedule").text


def test_a_server_staff_already_gave_is_kept_and_worked_around(weekend, calls):  # noqa: F811
    w = weekend
    w.server(w.match(1, 3), 1)
    give(w, 1)
    assert held(1) == [2, 3, 4, 1, 5, 6, 7]


def test_a_server_in_use_at_that_time_is_refused_with_the_reason(weekend, calls):  # noqa: F811
    w = weekend
    first, second = w.match(1, 0), w.match(1, 1)
    w.server(first, 3)
    calls.clear()
    w.server(second, 3)
    assert held(1)[:2] == [3, None] and calls == []
    page = w.client.get("/schedule").text
    assert f"Server 3 is taken at that time by Round 1: {first['a_name']} v {first['b_name']}" in page
    w.server(w.match(2, 1), 3)                               # another time: allowed
    assert held(2)[1] == 3


def test_when_a_server_dies_its_match_moves_to_one_that_is_free(weekend, calls):  # noqa: F811
    w = weekend
    give(w.at(FRI, "18:50"), 1)
    dead = w.match(1, 2)
    w.server(dead, 5)
    assert held(1)[2] == 3                                   # five is busy
    w.at(FRI, "19:50").result(w.match(1, 4)).server(dead, 5)
    assert held(1)[2] == 5                                   # its match is over
    w.post("/admin/schedule/station", match_id=str(dead["id"]), station="")
    assert held(1)[2] is None


def test_with_fewer_servers_than_matches_a_round_reuses_them_in_its_next_slot(weekend, calls, monkeypatch):  # noqa: F811
    monkeypatch.setattr(stations, "capacity", lambda: 5)
    give(weekend, 1)
    plan = sched.slot_plan()
    seen = [(plan[(1, *sorted((m["a_seed"], m["b_seed"])))], m["station"])
            for m in sched.get_matches() if m["round"] == 1]
    assert None not in [s for _slot, s in seen] and len(set(seen)) == 7
    assert max(s for _slot, s in seen) <= 5


def test_a_round_that_runs_out_of_servers_says_which_match_has_none(weekend, calls, monkeypatch):  # noqa: F811
    w = weekend
    plan = sched.slot_plan()
    monkeypatch.setattr(sched, "slot_plan", lambda n=None: plan)
    monkeypatch.setattr(stations, "capacity", lambda: 6)     # one died after the times were set
    give(w, 1)
    last = w.match(1, 6)
    assert held(1) == [1, 2, 3, 4, 5, 6, None]
    page = w.client.get("/schedule").text
    assert "No free server at that time for 1" in page and last["a_name"] in page


def test_every_round_of_the_playoffs_gets_servers_without_a_clash(weekend, calls):  # noqa: F811
    w = play_groups(weekend.at(SAT, "18:00"))
    w.post("/admin/bracket/generate")
    layout = {m["key"]: m["best_of"] for m in bracket.active_matches()}
    pressed = 0
    for _ in range(len(layout)):
        rows = bracket.get_bracket()
        due = [r for r in rows if r["status"] != "final" and r["team_a_id"] and r["team_b_id"]]
        if not due:
            break
        assert "Give this round its servers" in w.client.get("/bracket").text
        w.post("/admin/bracket/round-servers", mkeys=",".join(r["mkey"] for r in due))
        pressed += 1
        open_now = servers._open_matches()
        assert all(e["row"]["station"] for e in open_now if e["row"]["team_a_id"] and e["row"]["team_b_id"])
        assert not [e for e in open_now if e["row"]["station"]
                    and servers._holder(e, e["row"]["station"], open_now)]
        for r in due:
            w.post("/bracket/report", mkey=r["mkey"], score_b="0",
                   score_a=str(bracket.wins_for(layout[r["mkey"]])))
    assert pressed > 2 and all(r["status"] == "final" for r in bracket.get_bracket())


def test_a_playoff_server_in_use_is_refused_on_the_bracket_page(weekend, calls):  # noqa: F811
    w = play_groups(weekend.at(SAT, "18:00"))
    w.post("/admin/bracket/generate")
    a, b = [r["mkey"] for r in bracket.get_bracket() if r["stage"] == "PI"][:2]
    w.post("/admin/bracket/station", mkey=a, station="2").post("/admin/bracket/station", mkey=b, station="2")
    assert {r["mkey"]: r["station"] for r in bracket.get_bracket() if r["mkey"] in (a, b)} == {a: 2, b: None}
    assert "Server 2 is taken at that time by" in w.client.get("/bracket").text


def test_an_edition_with_no_dates_still_refuses_a_shared_server(weekend, calls, monkeypatch):  # noqa: F811
    monkeypatch.setattr(on_now.common, "event_tz", lambda name=None: None)
    monkeypatch.setattr("app.ics.days", lambda: None)
    weekend.server(weekend.match(1, 0), 3).server(weekend.match(1, 1), 3)
    assert held(1)[:2] == [3, None]


def test_only_staff_can_give_a_round_its_servers(weekend, calls):  # noqa: F811
    weekend.client.cookies.clear()
    for path, data in (("/admin/schedule/round-servers", {"round": "1"}),
                       ("/admin/bracket/round-servers", {"mkeys": "PI1"})):
        assert weekend.client.post(path, data=data, follow_redirects=False).status_code in (302, 303, 401, 403)
    assert held(1) == [None] * 7 and calls == []
