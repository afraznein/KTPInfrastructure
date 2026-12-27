"""Once seeds are locked, the Seeds page shows the stored order to staff and to
the public, says who chose it, and nothing hides or replaces it unasked."""
import re

import pytest

from app import seeding
from app import schedule as sched

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)
from test_event_staff_shell import staff  # noqa: F401  (fixture)
from test_staff_hand_seeds import _form, undrawn  # noqa: F401  (fixture)

PUBLISHED = "seeding_results_published:philly-2027"


def _vote(teams, order):
    for voter in teams:
        others = [t for t in order if t != voter]
        seeding.save_ballot(voter, {t: i for i, t in enumerate(others, 1)})


def _table(html, name):
    """The (seed, team) rows of the seeds table under the heading `name`."""
    body = html[html.index(f">{name}</h"):]
    body = body[body.index("<tbody>"):body.index("</tbody>")]
    rows = [re.findall(r"<td[^>]*>([^<]*)</td>", tr) for tr in body.split("<tr>")[1:]]
    return [(r[0], r[1].split(" · ")[0]) for r in rows]


def _names(sdb, order):
    names = {r["id"]: r["name"] for r in sdb.query_all("SELECT id, name FROM lan_teams")}
    return [(str(n), names[t]) for n, t in enumerate(order, 1)]


@pytest.fixture
def voted(undrawn, field):  # noqa: F811
    """Every team voted the same order, lowest id strongest."""
    order = sorted(field["public"])
    _vote(order, order)
    return order


def test_a_hand_order_is_what_staff_see(client, undrawn, field, staff, voted):
    hand = voted[::-1]
    client.post("/admin/seeds/set", data=_form(hand))
    page = client.get("/seeds").text
    assert _table(page, "Locked seeds") == _names(undrawn, hand)
    assert "set by staff, not by the vote" in page and "Vote score" not in page


def test_a_hand_order_is_what_the_public_sees(client, undrawn, field, voted):
    sched_order = voted[::-1]
    for n, t in enumerate(sched_order, 1):
        undrawn.execute("UPDATE lan_teams SET seed=%s WHERE id=%s", (n, t))
    seeding.set_setting(PUBLISHED, "1")
    page = client.get("/seeds").text
    assert _table(page, "Seeds") == _names(undrawn, sched_order)
    assert "They were set by staff, not by the vote." in page
    assert "Compute &amp; lock" not in page


def test_locked_vote_seeds_keep_their_scores(client, undrawn, field, staff, voted):
    client.post("/admin/poll/compute")
    page = client.get("/seeds").text
    assert _table(page, "Locked seeds") == _names(undrawn, voted)
    assert "Vote score" in page and "set by staff" not in page


def test_ballots_changed_after_the_lock_do_not_blame_staff(client, undrawn, field, staff, voted):
    client.post("/admin/poll/compute")
    _vote(voted, voted[::-1])
    page = client.get("/seeds").text
    assert _table(page, "Locked seeds") == _names(undrawn, voted)
    assert "set by staff" not in page and "Vote score" not in page
    assert "the ballots have changed since" in page


def test_hand_seeds_with_no_ballots_do_not_read_as_a_failed_vote(client, undrawn, field):
    seeding.set_setting(PUBLISHED, "1")
    page = client.get("/seeds").text
    assert "Seeds were set by staff." in page
    assert "No ballots yet" not in page and "Ballots in:" not in page
    assert len(_table(page, "Seeds")) == len(field["public"])


def test_opening_the_vote_over_locked_seeds_asks_first(client, undrawn, field, staff):
    assert sched.seeds_locked()
    r = client.post("/admin/poll/open", follow_redirects=False)
    assert r.status_code == 409 and not seeding.poll_is_open()
    assert "Seeds are already locked." in r.text
    form = r.text[r.text.index('class="staff-ask"'):]
    assert 'action="http://testserver/admin/poll/open"' in form and 'name="confirmed" value="1"' in form
    assert client.post("/admin/poll/open", data={"confirmed": "1"},
                       follow_redirects=False).status_code == 303
    assert seeding.poll_is_open()


def test_opening_the_first_vote_asks_nothing(client, undrawn, field, staff):
    undrawn.execute("UPDATE lan_teams SET seed=NULL")
    assert client.post("/admin/poll/open", follow_redirects=False).status_code == 303
    assert seeding.poll_is_open()


def test_seeds_are_not_locked_from_a_part_count(client, undrawn, field, staff, voted):
    undrawn.execute("UPDATE lan_teams SET seed=NULL")
    seeding.set_setting("poll_open", "1")
    r = client.post("/admin/poll/compute")
    assert r.status_code == 400 and "Close the vote first." in r.text
    assert undrawn.ids("SELECT seed FROM lan_teams") == set()


@pytest.mark.parametrize("poll, said", [("1", True), ("0", False)])
def test_publishing_during_the_vote_says_when_it_takes_effect(client, undrawn, field, staff, poll, said):
    seeding.set_setting("poll_open", poll)
    page = client.post("/admin/publish", data={"flag": "seeding_results_published", "publish": "1",
                                               "next": "/seeds"}).text
    assert ("Saved. The seeds will show once the vote is closed." in page) is said
    assert "The seeds will show once" not in client.get("/seeds").text  # said once
