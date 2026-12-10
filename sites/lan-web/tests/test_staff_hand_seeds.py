"""Staff can set the seed order by hand, before the Saturday matches exist."""
import re

import pytest

from app import registration, seeding
from app import schedule as sched

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)
from test_event_staff_shell import _main, staff  # noqa: F401  (fixtures)


@pytest.fixture
def undrawn(sdb, field, map_ballots, monkeypatch):  # noqa: F811
    monkeypatch.setattr(registration, "min_roster", lambda: 0)
    sdb.conn.execute("CREATE TABLE lan_admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER, "
                     "actor_name TEXT, action TEXT, target TEXT, old_value TEXT, new_value TEXT, "
                     "at TEXT DEFAULT CURRENT_TIMESTAMP)")
    return sdb


def _seeds(sdb, ids):
    return {r["id"]: r["seed"] for r in sdb.query_all("SELECT id, seed FROM lan_teams")
            if r["id"] in ids}


def _form(order):
    return {f"seed_{tid}": str(n) for n, tid in enumerate(order, 1)}


def test_staff_see_the_hand_seed_form_before_the_draw(client, undrawn, field, staff):
    page = _main(client.get("/seeds").text)
    assert 'action="http://testserver/admin/seeds/set"' in page
    for tid in field["public"]:
        assert f'name="seed_{tid}"' in page
    assert f'name="seed_{field["pending"]}"' not in page


def test_a_hand_order_is_written_and_logged(client, undrawn, field, staff):
    order = sorted(field["public"], reverse=True)
    r = client.post("/admin/seeds/set", data=_form(order), follow_redirects=False)
    assert r.status_code == 303
    assert _seeds(undrawn, field["public"]) == {tid: n for n, tid in enumerate(order, 1)}
    # A pending team never carries a seed into the draw.
    assert _seeds(undrawn, {field["pending"]}) == {field["pending"]: None}
    row = undrawn.query_one("SELECT action, new_value FROM lan_admin_audit")
    assert row == {"action": "seeds_set", "new_value": ",".join(map(str, order))}


def test_a_repeated_seed_is_refused_and_the_typed_order_kept(client, undrawn, field, staff):
    before = _seeds(undrawn, field["public"])
    order = sorted(field["public"])
    form = _form(order)
    form[f"seed_{order[1]}"] = "1"
    r = client.post("/admin/seeds/set", data=form)
    assert r.status_code == 400 and "Use each seed 1-5 exactly once." in r.text
    assert re.search(rf'name="seed_{order[1]}"[^>]*value="1"', r.text)
    assert _seeds(undrawn, field["public"]) == before
    assert undrawn.query_all("SELECT id FROM lan_admin_audit") == []


def test_seeds_cannot_change_under_built_matches(client, undrawn, field, staff):
    sched.materialize_matches()
    before = _seeds(undrawn, field["public"])
    r = client.post("/admin/seeds/set", data=_form(sorted(field["public"], reverse=True)))
    assert r.status_code == 400 and "already built" in r.text
    assert _seeds(undrawn, field["public"]) == before
    assert "/admin/seeds/set" not in _main(client.get("/seeds").text)


def test_seeds_cannot_be_set_while_the_vote_is_open(client, undrawn, field, staff):
    seeding.set_setting("poll_open", "1")
    before = _seeds(undrawn, field["public"])
    r = client.post("/admin/seeds/set", data=_form(sorted(field["public"], reverse=True)))
    assert r.status_code == 400 and _seeds(undrawn, field["public"]) == before


def test_a_player_cannot_set_seeds(client, undrawn, field):
    from conftest import sign_in
    sign_in(client, 7)
    r = client.post("/admin/seeds/set", data=_form(sorted(field["public"])), follow_redirects=False)
    assert r.status_code == 403


@pytest.mark.parametrize("typed, ok", [
    ({1: 2, 2: 1}, True),
    ({1: 1, 2: 1}, False),
    ({1: 1, 2: None}, False),
    ({1: 1}, False),
    ({1: 1, 2: 3}, False),
])
def test_hand_seed_problem(typed, ok):
    from app.routes import poll_routes
    assert (poll_routes.hand_seed_problem(typed, [1, 2]) == "") is ok
