"""One team's weekend on its page and in its calendar: the next match first and
prominent, then what is still to play, then results; group rounds on whatever
day staff put them; playoff series with an undecided side named by where it
comes from; and nothing at all before staff publish. Ids here are synthetic."""
import datetime
import json
import re

import pytest

from app import bracket, ics, team_matches
from app import schedule as sched
from conftest import sign_in

PLAYER, STAFF = 900000000000000001, 900000000000000002
FRI, SAT, SUN = datetime.date(2027, 6, 11), datetime.date(2027, 6, 12), datetime.date(2027, 6, 13)
DAYS = ics.Days("philly-2027", "Philly 2027", "", SAT, SUN, (FRI,))
TEAMS = [{"id": 100 + s, "name": f"Team {s}", "tag": f"T{s}", "seed": s} for s in range(1, 15)]


def _rows(rounds, statuses=None, maps=None):
    out, mid = [], 0
    for rnd, pairs in enumerate(rounds, 1):
        for a, b in pairs:
            mid += 1
            ta, tb = TEAMS[a - 1], TEAMS[b - 1]
            out.append({"id": mid, "round": rnd, "station": rnd, "map": (maps or {}).get(rnd),
                        "status": (statuses or {}).get(rnd, "scheduled"),
                        "team_a_id": ta["id"], "team_b_id": tb["id"], "score_a": None,
                        "score_b": None, "winner_team_id": None, "a_name": ta["name"],
                        "a_tag": ta["tag"], "a_seed": a, "b_name": tb["name"],
                        "b_tag": tb["tag"], "b_seed": b})
    return out


def _finish(row, winner_seed, a=3, b=1):
    row.update(status="final", score_a=a, score_b=b, winner_team_id=100 + winner_seed)


@pytest.fixture
def event(fake_db, monkeypatch):
    """Fourteen teams, a drawn group schedule, published; Team 1's player rostered."""
    rounds = sched.schedule_for(14)
    fake_db.rounds = rounds
    fake_db.matches = _rows(rounds, maps={1: "dod_anzio"})
    fake_db.bracket = []
    fake_db.settings = {"schedule_sat_published:philly-2027": "1"}
    monkeypatch.setattr(sched, "slot_plan", lambda n=None: sched.match_slots(rounds, 7))
    monkeypatch.setattr(sched, "edition", lambda: "philly-2027")
    from app import seeding
    monkeypatch.setattr(seeding, "edition", lambda: "philly-2027")
    monkeypatch.setattr(seeding, "get_setting",
                        lambda key, default=None, ed=None: fake_db.settings.get(key, default))
    monkeypatch.setattr(ics, "days", lambda: None)

    def ident(p):
        if not p or p[0] != PLAYER:
            return None
        return {"player_id": 2, "discord_id": PLAYER, "discord_name": "x", "display_name": "rifle",
                "steam_id": None, "is_captain": 0, "team_id": 101, "team_name": "Team 1",
                "team_tag": "T1", "seed": 1, "registered_by": 1, "approved_at": "2027-01-01"}

    (fake_db
     .add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", ident)
     .add("SELECT * FROM lan_teams WHERE id=%s", lambda p: next(
         ({**t, "approved_at": "2027-01-01", "registered_by": 1} for t in TEAMS if t["id"] == p[0]), None))
     .add("FROM lan_players WHERE team_id=%s", [])
     .add("FROM lan_demos", [])
     .add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "staff"}])
     .add("FROM lan_schedule m", lambda p: fake_db.matches)
     .add("FROM lan_bracket WHERE edition=%s LIMIT 1", lambda p: None)
     .add("FROM lan_bracket", lambda p: fake_db.bracket)
     .add("FROM lan_teams", TEAMS)
     .add("FROM lan_schedule", [])
     .add("FROM lan_settings", None))
    return fake_db


def _team1(event):
    return [m for m in event.matches if 101 in (m["team_a_id"], m["team_b_id"])]


# ── the list ─────────────────────────────────────────────────────────────
def test_next_is_the_first_match_not_final_and_results_follow_play(event):
    r1, r2, r3 = _team1(event)[:3]
    _finish(r1, 1)
    r2["status"] = "live"
    ts = team_matches.for_team(101)
    assert ts["next"]["label"] == "Round 2" and ts["next"]["status"] == "live"
    assert [m["label"] for m in ts["upcoming"]] == [f"Round {n}" for n in range(3, 7)]
    assert [m["label"] for m in ts["results"]] == ["Round 1"]
    assert ts["results"][0]["result"] == "W" and ts["results"][0]["our_score"] == 3


def test_every_team_in_a_fourteen_team_field_gets_six_timed_matches(event):
    for t in TEAMS:
        ts = team_matches.for_team(t["id"])
        rows = [ts["next"], *ts["upcoming"]]
        assert [m["label"] for m in rows] == [f"Round {n}" for n in range(1, 7)], t["name"]
        assert all(m["time"] for m in rows), t["name"]
        assert len({m["opponent"] for m in rows}) == 6, t["name"]
        assert t["name"] not in {m["opponent"] for m in rows}


def test_a_round_with_no_map_reads_tba(event, client):
    ts = team_matches.for_team(101)
    assert ts["next"]["map"] == "dod_anzio" and ts["upcoming"][0]["map"] is None
    page = client.get("/team/101").text
    assert "dod_anzio" in page and "Map TBA" in page


def test_group_rounds_on_friday_and_saturday(event, monkeypatch, client):
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    event.settings[sched.round_days_key()] = json.dumps({"1": FRI.isoformat(), "2": FRI.isoformat()})
    ts = team_matches.for_team(101)
    rows = [ts["next"], *ts["upcoming"]]
    assert [m["day_name"] for m in rows] == ["Friday"] * 2 + ["Saturday"] * 4
    assert ts["multi_day"] is True
    assert all(m["zone"] in ("EDT", "UTC-04:00") for m in rows)
    page = client.get("/team/101").text
    assert re.search(r'class="tm-next-when">Friday \d{1,2}:\d{2} [AP]M', page)
    assert "Saturday" in page
    cal = ics.team_feed(101, "Team 1")
    assert f"team101-sat-r1@wsdod-lan\r\nDTSTAMP:20260601T000000Z\r\nDTSTART:{FRI:%Y%m%d}T" in cal
    assert f"team101-sat-r3@wsdod-lan\r\nDTSTAMP:20260601T000000Z\r\nDTSTART:{SAT:%Y%m%d}T" in cal


def test_a_day_that_is_not_an_event_day_is_ignored(event, monkeypatch):
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    event.settings[sched.round_days_key()] = json.dumps({"1": "2027-07-04", "2": "nonsense"})
    assert sched.round_days() == {}
    assert sched.round_day(1) == SAT


def test_a_playoff_series_names_who_fills_the_undecided_side(event, monkeypatch, client):
    for m in event.matches:
        m["status"] = "final"
    event.settings["schedule_sun_published:philly-2027"] = "1"
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    event.bracket = [{"mkey": "QF1", "team_a_id": 101, "team_b_id": None, "a_name": "Team 1",
                      "b_name": None, "a_tag": "T1", "b_tag": None, "source_a": "seed:1",
                      "source_b": "W:PI2", "status": "pending", "station": None, "map": None,
                      "score_a": None, "score_b": None, "winner_team_id": None}]
    monkeypatch.setattr(bracket, "active_by_key", lambda: {
        "QF1": {"label": "Quarterfinal 1", "best_of": 3}, "PI2": {"label": "Play-in 2"}})
    monkeypatch.setattr(bracket, "match_time", lambda mkey: "12:00 PM")
    nm = team_matches.for_team(101)["next"]
    assert nm["stage"] == "Playoffs" and nm["pending"] == "Winner of Play-in 2"
    assert nm["day_name"] == "Sunday" and nm["time"] == "12:00 PM" and nm["best_of"] == 3
    page = client.get("/team/101").text
    assert "Winner of Play-in 2" in page and "Best of 3" in page and "Server TBA" in page
    assert "SUMMARY:Team 1 — Quarterfinal 1 vs Winner of Play-in 2" in ics.team_feed(101, "Team 1")


# ── the publish gate ─────────────────────────────────────────────────────
def test_an_unpublished_schedule_shows_nothing_to_the_public(event, monkeypatch, client):
    event.settings.clear()
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    ts = team_matches.for_team(101)
    assert ts["next"] is None and ts["upcoming"] == [] and ts["sat_hidden"] is True
    page = client.get("/team/101").text
    assert "Staff are finalising the schedule" in page
    assert "Team 11" not in page and "Coming up" not in page
    assert "VEVENT" not in ics.team_feed(101, "Team 1")
    assert team_matches.for_team(101, staff=True)["next"]["opponent"]    # control: staff see it


# ── the page ─────────────────────────────────────────────────────────────
def test_the_teams_own_player_sees_their_next_match_and_schedule(event, client):
    sign_in(client, PLAYER)
    page = client.get("/team/101").text
    assert "Your next match" in page and "Your schedule" in page
    assert 'id="schedule"' in page
    assert '/team/101#schedule">Your team' in client.get("/me").text


def test_a_visitor_sees_the_next_match_without_the_your(event, client):
    page = client.get("/team/101").text
    assert "Next match" in page and "Your next match" not in page
    opponent = team_matches.for_team(101)["next"]["opponent"]
    assert opponent in page.split('class="next-match tm-next"', 1)[1].split("</article>", 1)[0]


# ── staff put a round on another day ─────────────────────────────────────
@pytest.fixture
def staff(event, client, monkeypatch):
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    real = event.execute

    def execute(sql, params=None):
        if sql.startswith("INSERT INTO lan_settings"):
            event.settings[params[0]] = params[1]
        return real(sql, params)
    monkeypatch.setattr("app.db.execute", execute)
    sign_in(client, STAFF)
    return client


def test_staff_move_a_round_to_friday_and_back(event, staff):
    r = staff.post("/admin/schedule/round-day", data={"round": "2", "day": FRI.isoformat()},
                   follow_redirects=False)
    assert r.status_code == 303
    assert sched.round_days() == {2: FRI}
    assert any("schedule_round_day" in str(p) for _s, p in event.writes)
    staff.post("/admin/schedule/round-day", data={"round": "2", "day": SAT.isoformat()},
               follow_redirects=False)
    assert sched.round_days() == {}


def test_staff_cannot_pick_a_day_outside_the_event(event, staff):
    staff.post("/admin/schedule/round-day", data={"round": "2", "day": "2027-07-04"},
               follow_redirects=False)
    assert sched.round_days() == {}
    assert not any(s.startswith("INSERT INTO lan_settings") for s, _p in event.writes)


def test_only_staff_may_move_a_round(event, client):
    sign_in(client, PLAYER)
    r = client.post("/admin/schedule/round-day", data={"round": "2", "day": FRI.isoformat()},
                    follow_redirects=False)
    assert r.status_code in (302, 303, 401, 403)
    assert event.writes == []
