"""A dropped team through a whole weekend of real staff actions, and what the
site does when the edition's dates cannot hold its weekend format."""
import datetime as dt

import pytest

from app import auth, bracket, dropped, event_format, ics
from app import schedule as sched
from test_event_tables_per_edition import NEW, lite, running  # noqa: F401  (fixtures)
from test_watch_match_under_way import DAYS, FRI, SAT, SUN  # noqa: F401
from test_watch_match_under_way import weekend as drawn  # noqa: F401  (fixture)

REG_COLUMNS = {"registered_at", "approved_by", "pending_name", "pending_tag", "pending_name_at"}
TWO_DAY = ics.Days(NEW, "Philly 2027", "", SAT, SUN, ())


@pytest.fixture
def weekend(drawn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth, "is_master_admin", auth.is_admin)
    have = {r["name"] for r in drawn.lite.conn.execute("PRAGMA table_info(lan_teams)")}
    for col in REG_COLUMNS - have:
        drawn.lite.conn.execute(f"ALTER TABLE lan_teams ADD COLUMN {col}")
    return drawn


def series():
    return {r["mkey"]: r for r in bracket.get_bracket()}


def of(team):
    return [r for r in bracket.get_bracket() if team in (r["team_a_id"], r["team_b_id"])]


def play_groups(w, last=None):
    """Every open group match goes to the side with the lower team id, `last` losing all."""
    for m in sched.get_matches():
        if m["status"] != "final":
            a_wins = m["team_b_id"] == last or (m["team_a_id"] != last and m["team_a_id"] < m["team_b_id"])
            w.result(m, *((5, 2) if a_wins else (2, 5)))


@pytest.fixture
def gone(weekend):
    """A team that drops after round 1, with the group stage then played out."""
    w = weekend
    team = sched.get_matches()[0]["team_a_id"]
    w.at(FRI, "20:00").result(w.of(1, team)).post("/admin/team/drop", team_id=str(team))
    play_groups(w.at(SAT, "18:00"))
    return team


def test_a_dropped_team_keeps_its_seed_and_its_series_are_forfeited_when_drawn(weekend, gone):
    w = weekend
    w.post("/admin/bracket/generate")
    assert gone in bracket._stored_rank_map().values()
    mine = of(gone)
    ready = [r for r in mine if r["team_a_id"] and r["team_b_id"]]
    assert ready and all(r["status"] == "final" and r["winner_team_id"] != gone for r in ready)
    page = w.client.get("/bracket").text
    assert "Bracket drawn. Forfeited for dropped teams" in page and "DROPPED" in page
    log = w.lite.conn.execute("SELECT actor FROM lan_admin_audit WHERE action='result_forfeit' "
                              "AND target LIKE 'bracket:%'").fetchall()
    assert len(log) == len(ready) and all(r["actor"] for r in log)


def test_a_later_series_is_forfeited_once_its_opponent_is_known(weekend, gone):
    w = weekend
    w.post("/admin/bracket/generate")
    layout = {m["key"]: m["best_of"] for m in bracket.active_matches()}
    for _ in range(len(layout)):
        due = next((r for r in bracket.get_bracket()
                    if r["status"] != "final" and r["team_a_id"] and r["team_b_id"]), None)
        if due is None:
            break
        assert gone not in (due["team_a_id"], due["team_b_id"])   # never left open to play
        w.post("/bracket/report", mkey=due["mkey"], score_b="0",
               score_a=str(bracket.wins_for(layout[due["mkey"]])))
    assert all(r["status"] == "final" for r in series().values())
    assert len(of(gone)) > 1 and all(r["winner_team_id"] != gone for r in of(gone))


def test_the_bracket_can_still_be_rebuilt_until_a_series_is_played(weekend, gone):
    w = weekend
    w.post("/admin/bracket/generate").post("/admin/bracket/regenerate")
    assert any(r["status"] == "final" for r in of(gone))
    due = next(r for r in bracket.get_bracket()
               if r["status"] != "final" and r["team_a_id"] and r["team_b_id"])
    w.post("/bracket/report", mkey=due["mkey"], score_a="1", score_b="0")
    r = w.client.post("/admin/bracket/regenerate", follow_redirects=False)
    assert r.status_code == 400 and "already have reported results" in r.text


def test_a_team_dropped_after_its_last_group_match_is_still_marked(weekend):
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    team = sched.get_matches()[0]["team_a_id"]
    w.post("/admin/team/drop", team_id=str(team))
    assert set(dropped.teams()) == {team}
    w.post("/admin/bracket/generate")
    assert all(r["status"] == "final" for r in of(team) if r["team_a_id"] and r["team_b_id"])


def test_a_drop_made_by_mistake_can_be_taken_back(weekend):
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    team = sched.get_matches()[0]["team_a_id"]
    w.post("/admin/team/drop", team_id=str(team)).post("/admin/team/return", team_id=str(team))
    w.post("/admin/bracket/generate")
    assert dropped.teams() == {} and all(r["status"] == "pending" for r in of(team))
    assert "DROPPED" not in w.client.get("/bracket").text


def test_two_dropped_teams_drawn_together_leave_nothing_open(weekend):
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    w.post("/admin/bracket/generate")
    pair = next(r for r in bracket.get_bracket() if r["team_a_id"] and r["team_b_id"])
    for t in (pair["team_a_id"], pair["team_b_id"]):
        w.post("/admin/team/drop", team_id=str(t))
    for t in (pair["team_a_id"], pair["team_b_id"]):
        assert all(r["status"] == "final" for r in of(t) if r["team_a_id"] and r["team_b_id"])


# ── dates that cannot hold the format ────────────────────────────────────
def _playin(monkeypatch, days):
    monkeypatch.setattr(ics, "days", lambda: days)
    keys = [m["key"] for m in bracket.active_matches() if m["stage"] == "PI"]
    assert keys
    return bracket.active_layout(), keys


@pytest.mark.parametrize("days", [TWO_DAY, None])
def test_without_the_friday_the_evening_playin_goes_with_the_timetable(weekend, monkeypatch, days):
    layout, keys = _playin(monkeypatch, DAYS)
    assert {bracket.day_offset(k, layout) for k in keys} == {-1}
    layout, keys = _playin(monkeypatch, days)
    assert {bracket.day_offset(k, layout) for k in keys} == {0} and bracket.eve_rows() == []
    assert {m["best_of"] for m in layout["matches"] if m["stage"] == "PI"} == {1}
    rows = [label for _t, label, kind in sched.display_timetable(sched.slot_plan()) if kind == "round"]
    assert rows == [f"Round {n}" for n in range(1, 8)]


@pytest.mark.parametrize("path", ["/schedule", "/admin/terms"])
def test_staff_are_told_which_day_the_format_misses(weekend, monkeypatch, path):
    said = "weekend format also needs Friday, July 16"
    assert said not in weekend.client.get(path).text
    monkeypatch.setattr(ics, "days", lambda: TWO_DAY)
    assert said in weekend.client.get(path).text
    weekend.client.cookies.clear()
    assert said not in weekend.client.get(path).text


def test_an_edition_whose_format_uses_no_other_day_is_never_warned(weekend, monkeypatch, running):  # noqa: F811
    assert "no start and end date" in event_format.misfit(None)
    running("philly-2026")
    assert event_format.misfit(None) == event_format.misfit(TWO_DAY) == ""


# ── the draw after results ───────────────────────────────────────────────
def test_the_active_draw_cannot_change_once_a_group_match_has_a_result(weekend):
    w = weekend
    n, options = 14, sorted(sched.draw_options(14))
    w.post("/admin/schedule/set-draw", draw=options[0], n=str(n))
    before = sched.active_draw_key(n)
    w.at(FRI, "20:00").result(w.match(1))
    r = w.client.post("/admin/schedule/set-draw", data={"draw": options[-1], "n": str(n)},
                      follow_redirects=False)
    assert r.status_code == 400 and "already have results" in r.text
    assert sched.active_draw_key(n) == before
