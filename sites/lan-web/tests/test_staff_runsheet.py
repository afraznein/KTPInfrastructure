"""The run sheet on /admin: phases in order, the current one marked, the counts
staff steer by, and a link to every event page while those stay hidden."""
import pytest

from app import admin_runsheet as rs
from app import schedule as sched
from conftest import sign_in
from test_staff_a11y_confirms import STAFF, Seeded

REG_OPEN = {"open": True}


def M(rnd, done=False, station=None):
    return {"round": rnd, "team_a_id": 1, "team_b_id": 2, "status": "final" if done else "pending",
            "winner_team_id": 1 if done else None, "station": station}


def build(**kw):
    base = dict(reg={"open": False}, teams=8, pending=0, unpaid=0, checkin_open=False, not_checked_in=0,
                skip_poll_open=False, skip_map="anzio", seed_poll_open=False, seeds_locked=True,
                matches=[], bracket_rows=[], champion=None, placements_set=False,
                stats_published=False, awards_published=False)
    base.update(kw)
    return rs.build(**base)


def current(steps):
    now = [s["key"] for s in steps if s["current"]]
    assert len(now) <= 1
    return now[0] if now else None


def test_a_fresh_event_starts_at_registration():
    assert current(build(reg=REG_OPEN, teams=0, skip_map=None, seeds_locked=False)) == "registration"


def test_pending_teams_hold_registration_open():
    assert current(build(pending=2)) == "registration"


def test_check_in_is_next_and_counts_the_missing_teams():
    steps = build(not_checked_in=3)
    assert current(steps) == "checkin"
    assert (3, "teams not checked in") in steps[1]["counts"]


def test_group_stage_reports_round_n_of_m_and_what_is_missing():
    matches = [M(1, True), M(1, True), M(2, False, station=4), M(2, False), M(2, True), M(3), M(3)]
    steps = build(matches=matches)
    g = next(s for s in steps if s["key"] == "group")
    assert current(steps) == "group" and g["state"] == "round 2 of 3"
    assert (2, "matches this round with no result") in g["counts"]
    assert (1, "of them with no server") in g["counts"]


def test_everything_done_marks_nothing_current():
    steps = build(matches=[M(1, True)], bracket_rows=[{"team_a_id": 1, "team_b_id": 2, "status": "final",
                                                       "winner_team_id": 1}],
                  champion="Alpha", placements_set=True, stats_published=True, awards_published=True)
    assert current(steps) is None and all(s["done"] for s in steps)


def test_no_matches_is_not_a_finished_group_stage():
    g = rs.group_progress([])
    assert g["of"] == 0 and g["done"] is False


@pytest.fixture
def admin_page(client, monkeypatch):
    s = Seeded()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr("app.db." + fn, getattr(s, fn))
    monkeypatch.setattr(sched, "get_matches", lambda *a: [M(1, True), M(2)])
    sign_in(client, STAFF)
    r = client.get("/admin")
    assert r.status_code == 200, r.text[:300]
    return r.text


def test_admin_opens_with_the_run_sheet(admin_page):
    assert 'id="run-sheet"' in admin_page
    assert "<table" not in admin_page.split('id="run-sheet"')[0]
    assert '<details class="unit-card adm-team"' not in admin_page   # rosters have their own page
    assert admin_page.count('aria-current="step"') == 1


# Watch page left the staff sidebar on 2026-12-14: it has no staff controls (streams are set on
# Servers) and the public header carries it.
@pytest.mark.parametrize("path", ["/admin/registration", "/checkin", "/mapskip", "/seeds", "/schedule",
                                  "/bracket", "/placements", "/stations", "/admin/captain-dms"])
def test_every_event_step_is_linked_from_admin(admin_page, path):
    assert f'href="http://testserver{path}"' in admin_page or f'href="{path}"' in admin_page




def T(scheduled=False, pending=False, checked=False):
    return {"scheduled": scheduled, "pending": pending, "checked_in_at": "2027-01-02" if checked else None}


def test_check_in_counts_only_the_teams_the_board_lists():
    from app.routes.admin_routes import field_not_checked_in
    teams = [T(checked=True), T(), T(pending=True)]
    assert sum(1 for t in teams if not t["checked_in_at"]) == 2      # control: the pending team is unchecked too
    assert field_not_checked_in(teams, drawn=False) == 1
    drawn = [T(scheduled=True, checked=True), T(scheduled=True), T(), T(pending=True, scheduled=True)]
    assert field_not_checked_in(drawn, drawn=True) == 2              # once drawn, the schedule is the field
