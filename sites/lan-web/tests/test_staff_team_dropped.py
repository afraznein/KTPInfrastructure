"""Team dropped: every match the team has not played goes to its opponent as a
forfeit, played results stand, and the action is in the Staff log."""
import pytest

from app import bracket
from app import schedule as sched
from test_identity_fixes import ADMIN, audit, cfg, field, post, sdb, staff  # noqa: F401

GONE, OPP1, OPP2, OPP3 = 101, 102, 103, 104


@pytest.fixture
def event(sdb, field, monkeypatch):
    """The drawn event as the schedule and bracket modules report it, with their
    forfeit writers recording what they were asked to do."""
    gone = field["blue"]
    state = {
        "matches": [
            {"id": 1, "team_a_id": gone, "team_b_id": OPP1, "status": "final"},
            {"id": 2, "team_a_id": OPP2, "team_b_id": gone, "status": "pending"},
            {"id": 3, "team_a_id": gone, "team_b_id": OPP3, "status": "pending"},
            {"id": 4, "team_a_id": OPP1, "team_b_id": OPP2, "status": "pending"},
        ],
        "bracket": [
            {"mkey": "U1", "team_a_id": gone, "team_b_id": OPP1, "status": "pending"},
            {"mkey": "L1", "team_a_id": None, "team_b_id": OPP2, "status": "pending"},
            {"mkey": "L2", "team_a_id": None, "team_b_id": OPP3, "status": "pending"},
        ],
        "group": [], "playoff": [],
    }

    def group_ff(match_id, side, kind, request):
        state["group"].append((match_id, side, kind))
        next(m for m in state["matches"] if m["id"] == match_id)["status"] = "final"

    def playoff_ff(mkey, side, kind, request):
        state["playoff"].append((mkey, side, kind))
        next(r for r in state["bracket"] if r["mkey"] == mkey)["status"] = "final"
        if mkey == "U1":  # the loser drops into the lower bracket, as the cascade would seat it
            next(r for r in state["bracket"] if r["mkey"] == "L1")["team_a_id"] = gone

    monkeypatch.setattr(sched, "get_matches", lambda ed=None: [dict(m) for m in state["matches"]])
    monkeypatch.setattr(sched, "matches_exist", lambda: bool(state["matches"]))
    monkeypatch.setattr(sched, "record_forfeit", group_ff)
    monkeypatch.setattr(bracket, "get_bracket", lambda ed=None: [dict(r) for r in state["bracket"]])
    monkeypatch.setattr(bracket, "record_forfeit", playoff_ff)
    state["gone"] = gone
    return state


def test_every_unplayed_match_is_forfeited_to_the_opponent(staff, sdb, event):
    r = post(staff, "/admin/team/drop", team_id=event["gone"])
    assert r.status_code == 303 and r.headers["location"].endswith(f"#team-{event['gone']}")
    # Match 1 was played and stands; match 4 is not theirs.
    assert event["group"] == [(2, "a", "forfeit"), (3, "b", "forfeit")]
    # U1 is forfeited, which seats them in L1, which is forfeited in turn; L2 never had them.
    assert event["playoff"] == [("U1", "b", "forfeit"), ("L1", "b", "forfeit")]
    assert audit(sdb) == [(ADMIN, "team_drop", f"team:{event['gone']}", None,
                           "=Blue=: 2 group matches and 2 playoff series forfeited")]
    page = staff.get("/admin/rosters").text
    assert "Dropped =Blue=: 2 group matches and 2 playoff series recorded as forfeit wins" in page
    assert "DROPPED" in page


def test_a_series_still_waiting_on_an_opponent_is_reported(staff, sdb, event):
    event["bracket"][2]["team_a_id"] = event["gone"]
    event["bracket"][2]["team_b_id"] = None
    post(staff, "/admin/team/drop", team_id=event["gone"])
    assert ("L2", "b", "forfeit") not in event["playoff"]
    assert "still drawn into 1 playoff series without an opponent" in staff.get("/admin/rosters").text


def test_pressing_it_again_forfeits_nothing_twice(staff, sdb, event):
    post(staff, "/admin/team/drop", team_id=event["gone"])
    group, playoff = list(event["group"]), list(event["playoff"])
    post(staff, "/admin/team/drop", team_id=event["gone"])
    assert event["group"] == group and event["playoff"] == playoff
    assert len(audit(sdb)) == 1
    assert "has no unplayed match to forfeit" in staff.get("/admin/rosters").text


def test_without_a_draw_nothing_is_forfeited_or_logged(staff, sdb, event):
    event["matches"].clear()
    post(staff, "/admin/team/drop", team_id=event["gone"])
    assert event["group"] == event["playoff"] == [] and audit(sdb) == []
    assert "Delete the team instead" in staff.get("/admin/rosters").text


def test_a_past_editions_team_is_not_dropped(staff, sdb, field, event):
    past = sdb.one("SELECT team_id FROM lan_players WHERE id=?", field["past"])["team_id"]
    post(staff, "/admin/team/drop", team_id=past)
    assert event["group"] == event["playoff"] == [] and audit(sdb) == []


def test_only_staff_can_drop_a_team(client, sdb, event):
    from test_team_registration import OTHER, sign_in
    sign_in(client, OTHER)
    assert post(client, "/admin/team/drop", team_id=event["gone"]).status_code == 403
    assert event["group"] == [] and audit(sdb) == []


def test_a_drawn_team_offers_team_dropped_with_a_confirm(staff, sdb, event):
    page = staff.get("/admin/rosters").text
    at = page.index('action="http://testserver/admin/team/drop"')
    assert "data-confirm=" in page[at:at + 400]
