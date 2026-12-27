"""/watch shows the match being played on each server with nobody marking it live:
staff draw the schedule, give a match a server and results come in, all through
the real pages, and the feed is read at chosen moments of a 14-team weekend."""
import datetime as dt
import re

import pytest

from app import bracket, common, ics, on_now, registration, seeding, stations, terms
from app import schedule as sched
from app.routes import public
from conftest import sign_in
from test_event_tables_per_edition import NEW, STAFF, lite, running  # noqa: F401  (fixtures)

FRI, SAT, SUN = dt.date(2027, 7, 16), dt.date(2027, 7, 17), dt.date(2027, 7, 18)
DAYS = ics.Days(NEW, "Philly 2027", "", SAT, SUN, (FRI,))
EDT = dt.timezone(dt.timedelta(hours=-4))
AGE = re.compile(r"TIMESTAMPDIFF\(SECOND, `?(\w+)`?, NOW\(\)\)")


class Weekend:
    """The database and a clock both the app and its timestamps follow."""

    def __init__(self, client, lite, monkeypatch):  # noqa: F811
        self.client, self.lite, self.now = client, lite, None
        lite.conn.create_function("AGE_S", 1, self._age)
        lite.conn.create_function("NOW", 0, lambda: self.now.isoformat())
        query_all = lite.query_all
        monkeypatch.setattr(on_now.db, "query_all",
                            lambda sql, params=None: query_all(AGE.sub(r"AGE_S(\1)", sql), params))
        real = on_now.current
        monkeypatch.setattr(on_now, "current", lambda now=None: real(now or self.now))

    def _age(self, stamp):
        return int((self.now - dt.datetime.fromisoformat(stamp)).total_seconds())

    def at(self, day, clock):
        h, m = map(int, clock.split(":"))
        self.now = dt.datetime.combine(day, dt.time(h, m), EDT)
        return self

    def post(self, path, **data):
        seen = {t: self.lite.conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {t}").fetchone()[0]
                for t in ("lan_result_audit", "lan_admin_audit")}
        r = self.client.post(path, data=data, follow_redirects=False)
        for t, col in (("lan_result_audit", "created_at"), ("lan_admin_audit", "at")):
            self.lite.conn.execute(f"UPDATE {t} SET {col}=? WHERE id>?", (self.now.isoformat(), seen[t]))
        assert r.status_code == 303, r.text
        return self

    def match(self, rnd, nth=0):
        return [m for m in sched.get_matches() if m["round"] == rnd][nth]

    def of(self, rnd, team_id):
        return next(m for m in sched.get_matches()
                    if m["round"] == rnd and team_id in (m["team_a_id"], m["team_b_id"]))

    def server(self, m, n):
        return self.post("/admin/schedule/station", match_id=str(m["id"]), station=str(n))

    def result(self, m, a=5, b=2):
        return self.post("/schedule/report", match_id=str(m["id"]), score_a=str(a), score_b=str(b))

    def on(self):
        """server -> the label the public feed shows on it."""
        public._hud_cache["until"] = 0.0
        return {s["server"]: s["match"]["label"]
                for s in self.client.get("/watch/servers.json").json()["servers"] if s["match"]}


@pytest.fixture
def weekend(client, lite, running, monkeypatch):  # noqa: F811
    running(NEW)
    monkeypatch.setattr(registration, "min_roster", lambda: 0)
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    monkeypatch.setattr(common, "event_tz", lambda name=None: EDT)
    monkeypatch.setattr(stations, "capacity", lambda: 7)
    monkeypatch.setattr(stations, "seat_capacity", lambda: 7)
    monkeypatch.setattr(terms, "edition_record", lambda ed: terms.Edition(key=ed, server_count=7))
    monkeypatch.setattr(public, "_fetch_hud_servers", lambda: {})
    lite.field(NEW, 14)
    lite.insert("lan_admins", discord_id=STAFF, label="staff")
    for flag in ("schedule_sat_published", "schedule_sun_published"):
        seeding.set_setting(seeding.flag_key(flag), "1")
    sign_in(client, STAFF)
    # Philly 2027: rounds 1 and 2 on Friday at 7:00 and 8:15 PM, the rest from noon Saturday.
    return Weekend(client, lite, monkeypatch).at(FRI, "12:00").post("/admin/schedule/generate")


def test_a_group_match_shows_from_its_start_until_its_result(weekend):
    w = weekend
    m = w.match(1)
    w.at(FRI, "18:40").server(m, 3)
    assert w.on() == {}                                   # called early: not started
    assert w.at(FRI, "19:05").on() == {3: "Round 1"}
    assert sched.get_matches()[0]["status"] == "pending"   # nobody marked anything
    page = w.client.get("/watch").text
    assert "Round 1" in page and m["a_name"] in page
    assert w.at(FRI, "19:55").result(m).on() == {}


def test_a_match_with_no_server_is_on_none(weekend):
    assert weekend.at(FRI, "19:05").on() == {}


def test_servers_given_out_hours_ahead_do_not_show_later_rounds(weekend):
    w = weekend
    for rnd in (1, 2, 3):
        for i in range(7):
            w.server(w.match(rnd, i), i + 1)
    assert w.at(FRI, "19:30").on() == {n: "Round 1" for n in range(1, 8)}


def test_a_round_running_late_holds_the_next_one_back(weekend):
    w = weekend
    first = w.match(1)
    second = w.of(2, first["team_a_id"])
    w.at(FRI, "18:55").server(first, 3).server(second, 5)
    # Round 2 is due, but one of its teams is still playing round 1.
    assert w.at(FRI, "20:30").on() == {3: "Round 1"}
    w.result(first)
    other = w.of(1, second["team_a_id"] if second["team_b_id"] == first["team_a_id"] else second["team_b_id"])
    assert w.on() == {}                                   # its opponent has not finished either
    assert w.result(other).on() == {5: "Round 2"}


def test_a_late_match_is_timed_from_its_call_not_its_slot(weekend):
    w = weekend
    m = w.match(1)
    w.at(FRI, "21:10").server(m, 3)                       # two hours behind
    assert w.at(FRI, "22:00").on() == {3: "Round 1"}


def test_a_result_nobody_entered_stops_showing(weekend):
    w = weekend
    w.at(FRI, "18:55").server(w.match(1), 3)
    assert w.at(FRI, "20:55").on() == {3: "Round 1"}      # 75 minutes and the overrun
    assert w.at(FRI, "21:05").on() == {}


def test_a_team_that_has_played_on_ends_its_unreported_match(weekend):
    w = weekend
    first = w.match(1)
    w.at(FRI, "18:55").server(first, 3)
    w.at(FRI, "20:20").result(w.of(2, first["team_a_id"]))
    assert w.on() == {}


def test_a_forfeit_written_for_a_later_round_does_not_end_this_one(weekend):
    w = weekend
    first = w.match(1)
    w.at(FRI, "18:55").server(first, 3)
    later = w.of(5, first["team_a_id"])
    w.at(FRI, "19:20").post("/admin/schedule/forfeit", match_id=str(later["id"]), kind="forfeit", winner="a")
    assert w.on() == {3: "Round 1"}


def test_the_public_sees_nothing_before_the_schedule_is_published(weekend):
    w = weekend
    w.at(FRI, "18:55").server(w.match(1), 3)
    seeding.set_setting(seeding.flag_key("schedule_sat_published"), "0")
    assert w.at(FRI, "19:05").on() == {}
    assert "Round 1" in w.client.get("/watch").text       # staff preview


def test_a_play_in_shows_without_a_first_map_reported(weekend):
    w = weekend.at(SAT, "18:00")
    for m in sched.get_matches():
        w.result(m)
    w.at(SAT, "18:30").post("/admin/bracket/generate")
    row = next(r for r in bracket.get_bracket() if r["mkey"].startswith("PI"))
    label = bracket.active_by_key()[row["mkey"]]["label"]
    w.at(SAT, "19:00").post("/admin/bracket/station", mkey=row["mkey"], station="2")
    assert w.on() == {}
    assert w.at(SAT, "19:35").on() == {2: label}
    assert w.at(SAT, "23:20").on() == {}                  # never reported: three hours and the overrun
    # A map reported shows it was played, and restarts the clock.
    w.at(SAT, "22:00").post("/bracket/report", mkey=row["mkey"], score_a="1", score_b="0")
    assert w.at(SAT, "23:20").on() == {2: label}
    w.post("/bracket/report", mkey=row["mkey"], score_a="2", score_b="0")
    assert w.on() == {}


def test_a_series_under_way_shows_even_with_no_event_dates(weekend, monkeypatch):
    w = weekend.at(SAT, "18:00")
    for m in sched.get_matches():
        w.result(m)
    w.post("/admin/bracket/generate")
    a, b = [r["mkey"] for r in bracket.get_bracket() if r["mkey"].startswith("PI")][:2]
    w.at(SAT, "19:00").post("/admin/bracket/station", mkey=a, station="2")
    w.post("/admin/bracket/station", mkey=b, station="3")
    w.at(SAT, "20:00").post("/bracket/report", mkey=a, score_a="1", score_b="0")
    monkeypatch.setattr(ics, "days", lambda: None)
    assert list(w.on()) == [2]


@pytest.mark.parametrize("path,data", [("/admin/schedule/station", {"match_id": "1"}),
                                       ("/admin/bracket/station", {"mkey": "PI1"})])
def test_a_team_name_cannot_put_a_link_in_the_call(client, fake_db, monkeypatch, path, data):
    from app import notify, servers
    sent = []
    monkeypatch.setattr(notify, "notify_captains", lambda ids, text: sent.append(text))
    monkeypatch.setattr(servers, "refusal", lambda *a: "")
    row = {"round": 1, "team_a_id": 1, "team_b_id": 2, "a_name": "[rules](https://example.test)", "b_name": "Bravo"}
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "staff"}])
    fake_db.add("ta.name a_name, tb.name b_name", row)
    fake_db.add("SELECT 1 FROM lan_bracket WHERE mkey", {"1": 1})
    sign_in(client, STAFF)
    client.post(path, data={**data, "station": "3"}, follow_redirects=False)
    [text] = sent
    assert "[rules](" not in text and "**Bravo**" in text and "Server 3" in text
