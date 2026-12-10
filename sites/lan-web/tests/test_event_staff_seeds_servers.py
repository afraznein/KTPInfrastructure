"""Staff run the seeding vote one step at a time, and keep each server's state
true at a round change without touching its set-once fields."""
import html as htmllib
import re

from app import seeding

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)
from test_event_staff_shell import _actions, _main, drawn, staff  # noqa: F401  (fixtures)

STEPS = {"/admin/poll/open", "/admin/poll/close", "/admin/poll/compute", "/admin/publish"}


def _tools(page):
    """The staff tools, before the draw panels Q6 keeps as they are."""
    return re.split(r'<section class="chapter" id="(?:sos-audit|sched-decision)"', page)[0]


def _visible(html):
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    return htmllib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)))


def _steps(page):
    return [a for a in _actions(page) if a in STEPS]


def _seed_page(client):
    return _tools(_main(client.get("/seeds").text))


def test_an_open_vote_shows_only_close_and_names_who_has_not_voted(client, drawn, field, staff):
    seeding.set_setting("poll_open", "1")
    voter, *rest = sorted(field["public"])
    seeding.save_ballot(voter, {t: i for i, t in enumerate(rest, 1)})
    page = _seed_page(client)
    assert _steps(page) == ["/admin/poll/close"]
    close = re.search(r'<form[^>]*/admin/poll/close"[^>]*>', page).group(0)
    assert "data-confirm=" in close
    waiting = re.search(r'<p class="sd-waiting">([^<]+)</p>', page).group(1)
    names = {t["id"]: t["name"] for t in drawn.query_all("SELECT id, name FROM lan_teams")}
    # Names only, in the page's own order: no rank and no score.
    assert waiting == "Waiting on: " + ", ".join(sorted(names[t] for t in rest)) + "."
    assert "1 of 5 ballots in" in page


def test_a_closed_vote_with_ballots_shows_only_lock_and_it_asks(client, drawn, field, staff, monkeypatch):
    from app import schedule as sched
    monkeypatch.setattr(sched, "seeds_locked", lambda: False)
    monkeypatch.setattr(sched, "matches_exist", lambda: False)  # once drawn, the lock is gone
    voter, *rest = sorted(field["public"])
    seeding.save_ballot(voter, {t: i for i, t in enumerate(rest, 1)})
    page = _seed_page(client)
    assert _steps(page) == ["/admin/poll/compute"]
    lock = re.search(r'<form[^>]*/admin/poll/compute"[^>]*>', page).group(0)
    assert "data-confirm=" in lock and "Lock seeds" in page


def test_a_vote_not_yet_run_shows_only_open(client, drawn, staff, monkeypatch):
    from app import schedule as sched
    monkeypatch.setattr(sched, "seeds_locked", lambda: False)
    assert _steps(_seed_page(client)) == ["/admin/poll/open"]


def test_locked_seeds_show_only_publish(client, drawn, field, staff):
    voter, *rest = sorted(field["public"])
    seeding.save_ballot(voter, {t: i for i, t in enumerate(rest, 1)})
    page = _seed_page(client)  # the field fixture's teams already carry seeds
    assert _steps(page) == ["/admin/publish"]
    assert "Publish the seeds" in page


def test_the_seeds_tools_use_the_staff_words(client, drawn, field, staff):
    seeding.set_setting("poll_open", "1")
    text = _visible(_seed_page(client))
    for word in ("Compute", "poll", "Poll", "Command", "STAFF"):
        assert word not in text, word
    assert "<style" not in _seed_page(client)


def _servers(client):
    return _main(client.get("/stations").text)


def test_servers_put_status_and_now_playing_up_front(client, drawn, staff):
    page = _servers(client)
    assert "station" not in _visible(page).lower()
    assert "<style" not in page
    assert not re.search(r"<thead>.*?<td", page, re.S)
    forms = re.findall(r'<form[^>]*/admin/station/edit".*?</form>', page, re.S)
    assert len(forms) == 1
    form = forms[0]
    named = set(re.findall(r'name="(\w+)"', form))
    assert {"label", "connect", "password", "now_playing", "status", "sort_order"} <= named
    out, inside = form.split("<details", 1)
    for f in ("status", "now_playing"):
        assert f'name="{f}"' in out and f'name="{f}"' not in inside
    for f in ("label", "connect", "password", "sort_order"):
        assert f'name="{f}"' in inside and f'name="{f}"' not in out


def test_a_status_change_leaves_the_set_once_fields_alone(client, drawn, staff):
    before = drawn.query_one("SELECT * FROM lan_stations")
    form = re.search(r'<form[^>]*/admin/station/edit".*?</form>', _servers(client), re.S).group(0)
    data = dict(re.findall(r'<input[^>]*name="(\w+)"[^>]*value="([^"]*)"', form))
    data.update(status="done", now_playing="Next up")
    r = client.post("/admin/station/edit", data=data, follow_redirects=False)
    assert r.status_code == 303
    after = drawn.query_one("SELECT * FROM lan_stations")
    assert (after["status"], after["now_playing"]) == ("done", "Next up")
    for col in ("label", "connect", "password", "sort_order"):
        assert after[col] == before[col], col
