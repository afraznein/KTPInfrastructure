"""A team registration awaiting staff approval is not in the event. Seeding, the
Saturday draw, the bracket and the event-day lists read only staff-added teams
and approved registrations. A team the generated schedule already holds stays
in it until staff regenerate, so un-approving or renaming never reshapes a draw
the other teams are playing to."""
import re

import pytest
from fastapi import HTTPException

from app import awards, bracket, config, registration, seeding
from app import schedule as sched
from app.routes import mappoll_routes, poll_routes

from test_award_board import board_db  # noqa: F401  (fixture)
from test_edition_isolation import NEW, OLD, edition, sdb  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def _no_roster_minimum(monkeypatch):
    """These fields are teams without players; the seeding minimum is held in test_roster_window."""
    from app import registration
    monkeypatch.setattr(registration, "min_roster", lambda: 0)

EXTRA = """
CREATE TABLE lan_players (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT, team_id INTEGER, display_name TEXT,
  discord_id INTEGER, steam_id TEXT, is_captain INTEGER DEFAULT 0, is_sub INTEGER DEFAULT 0,
  checked_in_at TEXT, invite_id INTEGER);
CREATE TABLE lan_invites (id INTEGER PRIMARY KEY, accepted_at TEXT);
CREATE TABLE lan_demos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL DEFAULT 'philly-2026', team_id INTEGER, schedule_id INTEGER,
  bracket_mkey TEXT, category TEXT, uploaded_at TEXT, stored_name TEXT);
"""


def _team(sdb, ed, name, seed=None, registered_by=None, approved=False):
    return sdb.execute(
        "INSERT INTO lan_teams (edition, name, seed, registered_by, approved_at) VALUES (%s, %s, %s, %s, %s)",
        (ed, name, seed, registered_by, "2026-11-28 12:00:00" if approved else None))


@pytest.fixture
def field(sdb, edition, monkeypatch):  # noqa: F811
    """Four staff-added teams, one approved registration and one pending one,
    plus a past edition's approved and pending teams."""
    sdb.conn.executescript(EXTRA)
    sdb.conn.create_function("CONCAT", -1, lambda *a: "".join(str(x) for x in a))
    staff = [_team(sdb, NEW, f"Staff {s}", seed=s) for s in range(1, 5)]
    approved = _team(sdb, NEW, "Approved", seed=5, registered_by=111, approved=True)
    pending = _team(sdb, NEW, "Pending", seed=6, registered_by=222)
    _team(sdb, OLD, "Old approved", seed=1, registered_by=333, approved=True)
    _team(sdb, OLD, "Old pending", seed=2, registered_by=444)
    for tid in staff + [approved, pending]:
        sdb.execute("INSERT INTO lan_players (edition, team_id, display_name, is_captain) "
                    "VALUES (%s, %s, %s, 1)", (NEW, tid, f"captain {tid}"))
    edition(NEW)
    monkeypatch.setattr(registration, "settings", config.settings)
    return {"staff": staff, "approved": approved, "pending": pending,
            "public": set(staff) | {approved}}


def _scheduled(sdb):
    return sdb.ids("SELECT team_a_id, team_b_id FROM lan_schedule")


def _unapprove(sdb, tid):
    sdb.execute("UPDATE lan_teams SET approved_at=NULL WHERE id=%s", (tid,))


def test_a_pending_registration_is_not_in_the_draw(sdb, field):
    assert sched.team_count() == 5
    assert {t["id"] for t in sched.seed_map().values()} == field["public"]
    assert sched.seeds_locked()
    sched.materialize_matches()
    assert _scheduled(sdb) == field["public"]
    assert len(sched.get_matches()) == sum(len(r) for r in sched.schedule_for(5))


def test_approving_a_registration_puts_it_in_the_field(sdb, field):
    sdb.execute("UPDATE lan_teams SET approved_at='2026-11-28' WHERE id=%s", (field["pending"],))
    assert sched.team_count() == 6
    sched.materialize_matches()
    assert _scheduled(sdb) == field["public"] | {field["pending"]}


def test_staff_added_teams_need_no_approval(sdb, field):
    sdb.execute("DELETE FROM lan_teams WHERE registered_by IS NOT NULL")
    assert sched.team_count() == 4
    sched.materialize_matches()
    assert _scheduled(sdb) == set(field["staff"])


def test_seeding_ranks_only_public_teams_and_clears_a_pending_teams_seed(sdb, field):
    ids = sorted(field["public"] | {field["pending"]})
    for voter in ids:
        others = [t for t in ids if t != voter]
        seeding.save_ballot(voter, {t: i for i, t in enumerate(others, 1)})
    standing, _, _ = seeding.compute_and_store()
    assert set(standing) == field["public"]
    seeds = {r["name"]: r["seed"] for r in sdb.query_all("SELECT name, seed FROM lan_teams")}
    assert seeds["Pending"] is None
    assert sorted(v for k, v in seeds.items() if not k.startswith(("Old", "Pending"))) == [1, 2, 3, 4, 5]
    assert (seeds["Old approved"], seeds["Old pending"]) == (1, 2)


def test_the_seeding_poll_and_map_poll_refuse_a_pending_team(field):
    teams = poll_routes._teams_by_id()
    assert set(teams) == field["public"]
    with pytest.raises(HTTPException) as e:
        poll_routes._require_seeded_team(teams, {"team_id": field["pending"]})
    assert e.value.status_code == 403
    poll_routes._require_seeded_team(teams, {"team_id": field["approved"]})
    with pytest.raises(HTTPException):
        mappoll_routes._require_field_team({"team_id": field["pending"]})
    mappoll_routes._require_field_team({"team_id": field["staff"][0]})


def test_the_bracket_never_seeds_a_pending_team(sdb, field):
    assert bracket.active_count() == 5
    sched.materialize_matches()
    sdb.execute("UPDATE lan_schedule SET status='final', score_a=5, score_b=1, winner_team_id=team_a_id")
    bracket.generate_bracket()
    assert seeding.get_setting("playoff_team_count") == "5"
    assert sdb.ids("SELECT team_a_id, team_b_id FROM lan_bracket") <= field["public"]
    assert field["pending"] not in sdb.ids("SELECT team_a_id, team_b_id FROM lan_bracket")


def test_award_targets_skip_a_pending_team_and_its_players(field):
    assert {t["label"] for t in awards.targets("team")} == {"Staff 1", "Staff 2", "Staff 3", "Staff 4", "Approved"}
    assert not any("Pending" in p["label"] for p in awards.targets("player"))
    assert len(awards.targets("player")) == 5


def test_unapproving_a_scheduled_team_keeps_it_in_the_schedule(sdb, field):
    sched.materialize_matches()
    plan = sched.slot_plan()
    _unapprove(sdb, field["approved"])
    assert sched.team_count() == 5
    assert field["approved"] in {t["id"] for t in sched.seed_map().values()}
    assert sched.seeds_locked()
    assert sched.slot_plan() == plan
    assert _scheduled(sdb) == field["public"]
    sdb.execute("UPDATE lan_schedule SET status='final', score_a=5, score_b=1, winner_team_id=team_a_id")
    bracket.generate_bracket()
    assert seeding.get_setting("playoff_team_count") == "5"


def test_regenerating_drops_a_team_that_went_back_to_pending(sdb, field):
    sdb.execute("UPDATE lan_teams SET seed=5 WHERE id=%s", (field["staff"][1],))
    sdb.execute("UPDATE lan_teams SET seed=2 WHERE id=%s", (field["approved"],))
    sched.materialize_matches()
    _unapprove(sdb, field["approved"])
    with pytest.raises(ValueError, match="Seeds are not locked"):
        sched.materialize_matches()
    seeding.compute_and_store()
    sched.materialize_matches()
    assert _scheduled(sdb) == set(field["staff"])
    assert sched.team_count() == 4


def test_a_past_editions_teams_in_a_stale_schedule_do_not_join_the_field(sdb, field):
    old = sdb.query_all("SELECT id FROM lan_teams WHERE edition=%s", (OLD,))
    a, b = (r["id"] for r in old)
    sdb.execute("INSERT INTO lan_schedule (round, team_a_id, team_b_id, status) VALUES (1, %s, %s, 'pending')",
                (a, b))
    assert sched.team_count() == 5
    assert {t["id"] for t in sched.seed_map().values()} == field["public"]


def _text(resp):
    assert resp.status_code == 200, resp.text[:400]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", resp.text))


@pytest.mark.parametrize("path", ["/teams", "/checkin", "/demos"])
def test_public_pages_list_no_pending_registration(client, sdb, field, path):
    sdb.conn.execute("CREATE TABLE IF NOT EXISTS lan_admin_audit (id INTEGER PRIMARY KEY, action TEXT, target TEXT)")
    sched.materialize_matches()  # /demos shows the public a placeholder until the draw
    html = client.get(path).text
    if path == "/teams":  # listed only as waiting, with no roster or link
        assert "Pending" in html.split('id="waiting-h"', 1)[1]
        assert "captain " + str(field["pending"]) not in html
        html = html.split('id="waiting-h"', 1)[0]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))
    assert "Approved" in text
    assert "Staff 1" in text
    assert "Pending" not in text
    assert "Old approved" not in text


def test_the_admin_home_marks_a_pending_registration(client, board_db, monkeypatch):
    from test_award_board import as_staff
    monkeypatch.setattr(sched, "seeds_locked", lambda: False)
    monkeypatch.setattr(sched, "matches_exist", lambda: True)
    monkeypatch.setattr(sched, "get_matches", lambda *a: [{"team_a_id": 2, "team_b_id": 3}])
    monkeypatch.setattr(bracket, "bracket_exists", lambda: False)
    board_db.add("FROM lan_teams WHERE edition=%s ORDER BY", [
        {"id": 1, "name": "Staff team", "tag": None, "seed": 1, "registered_by": None, "approved_at": None},
        {"id": 2, "name": "Approved team", "tag": None, "seed": 2, "registered_by": 111,
         "approved_at": "2026-11-28"},
        {"id": 3, "name": "Renamed team", "tag": None, "seed": 3, "registered_by": 222, "approved_at": None},
        {"id": 4, "name": "New team", "tag": None, "seed": None, "registered_by": 333, "approved_at": None},
    ])
    board_db.add("SELECT p.discord_id, p.display_name", [])
    board_db.add("FROM lan_players WHERE team_id=%s", [])
    board_db.add("FROM lan_invites WHERE edition=%s", [])
    board_db.add("FROM lan_admin_audit WHERE action='team_drop'", [])
    as_staff(board_db, client)
    page = re.sub(r"\s+", " ", client.get("/admin/rosters").text)
    assert page.count("PENDING APPROVAL") == 2
    blocks = {b.split("<strong>", 1)[1].split("</strong>", 1)[0]: b
              for b in page.split('<details class="unit-card adm-team"')[1:]}
    assert "PENDING APPROVAL" in blocks["Renamed team"] and " open>" in blocks["Renamed team"][:40]
    assert "kept in the generated schedule until it is regenerated" in blocks["Renamed team"]
    assert "not in the seeding, draw or bracket" in blocks["New team"]
    assert "PENDING APPROVAL" not in blocks["Staff team"]
    assert "PENDING APPROVAL" not in blocks["Approved team"]


def test_a_team_approved_after_the_draw_is_not_ranked_or_seeded(sdb, field):
    sched.materialize_matches()
    sdb.execute("UPDATE lan_teams SET approved_at='2026-11-28' WHERE id=%s", (field["pending"],))
    assert sched.team_count() == 5
    assert field["pending"] not in {t["id"] for t in awards.targets("team")}
    sdb.execute("UPDATE lan_schedule SET status='final', score_a=5, score_b=1, winner_team_id=team_a_id")
    bracket.generate_bracket()
    assert seeding.get_setting("playoff_team_count") == "5"
    assert field["pending"] not in sdb.ids("SELECT team_a_id, team_b_id FROM lan_bracket")
