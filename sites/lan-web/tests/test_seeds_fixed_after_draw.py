"""Once the Saturday matches exist, "Lock seeds" can no longer renumber the field."""
from app import seeding
from app import schedule as sched

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)
from test_event_staff_shell import _main, staff  # noqa: F401  (fixtures)
from test_staff_hand_seeds import undrawn  # noqa: F401  (fixture)


def _seeds(sdb):
    return {r["id"]: r["seed"] for r in sdb.query_all("SELECT id, seed FROM lan_teams WHERE edition=%s",
                                                       (NEW,))}


def test_lock_seeds_is_refused_once_matches_exist(client, undrawn, field, staff):
    # A drawn team sent back to pending is no longer seedable, so a recompute would
    # strip its seed and renumber the rest under the built matches.
    sched.materialize_matches()
    undrawn.execute("UPDATE lan_teams SET approved_at=NULL WHERE id=%s", (field["approved"],))
    before = _seeds(undrawn)
    r = client.post("/admin/poll/compute", follow_redirects=False)
    assert r.status_code == 400 and "already built" in r.text
    assert _seeds(undrawn) == before
    assert undrawn.query_all("SELECT id FROM lan_admin_audit WHERE action='seeds_compute'") == []


def test_the_lock_button_is_gone_once_matches_exist(client, undrawn, field, staff):
    sched.materialize_matches()
    # A drawn team without a seed reads as "not locked", which is when the button used to show.
    undrawn.execute("UPDATE lan_teams SET seed=NULL WHERE id=%s", (field["approved"],))
    assert sched.matches_exist() and not sched.seeds_locked()
    voter, ranked = sorted(field["staff"])[:2]
    undrawn.execute("INSERT INTO lan_seed_ballots (voting_team_id, ranked_team_id, rank_pos) "
                    "VALUES (%s, %s, 1)", (voter, ranked))
    page = _main(client.get("/seeds").text)
    assert "Seeds are not locked yet." in page
    assert "/admin/poll/compute" not in page
    assert "cannot be recomputed" in page


def test_lock_seeds_still_works_before_the_draw(client, undrawn, field, staff):
    r = client.post("/admin/poll/compute", follow_redirects=False)
    assert r.status_code == 303
    assert undrawn.query_one("SELECT action FROM lan_admin_audit") == {"action": "seeds_compute"}
    assert not sched.matches_exist() and seeding.poll_is_open() is False
