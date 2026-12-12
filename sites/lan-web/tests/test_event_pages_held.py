"""While the running edition has no schedule of its own, the event-weekend pages
show the public a placeholder: the tables behind them carry no edition, so all
they hold is an earlier event's results. Staff still see the working page."""
import re

import pytest

from app import auth, event_field, seeding
from app import schedule as sched
from conftest import sign_in

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, OLD, edition, sdb  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def _no_roster_minimum(monkeypatch):
    """These fields are teams without players; the seeding minimum is held in test_roster_window."""
    from app import registration
    monkeypatch.setattr(registration, "min_roster", lambda: 0)
    # /teams' waiting list reads the staff log, which these fields do not carry.
    monkeypatch.setattr(registration, "waiting_teams", lambda: [])


@pytest.fixture(autouse=True)
def _staff_log(request):
    """The place count reads the staff log for sent-back teams; an empty one sends none back."""
    if "sdb" in request.fixturenames:
        request.getfixturevalue("sdb").conn.execute(
            "CREATE TABLE IF NOT EXISTS lan_admin_audit (id INTEGER PRIMARY KEY, action TEXT, target TEXT)")

HELD = ["/schedule", "/bracket", "/placements", "/awards", "/gallery", "/demos"]
# Schedule and Playoffs share one head and say when the schedule will exist.
PLACEHOLDER = {"/schedule": "The schedule is drawn once registration closes and teams are seeded.",
               "/bracket": "The schedule is drawn once registration closes and teams are seeded."}
OTHER = "will appear here once the event schedule is set"


def _old_event(sdb):
    """A past edition's played group match and final, the way they sit in the table."""
    a = sdb.query_one("SELECT id FROM lan_teams WHERE name='Old approved'")["id"]
    b = sdb.query_one("SELECT id FROM lan_teams WHERE name='Old pending'")["id"]
    sdb.execute("INSERT INTO lan_schedule (round, team_a_id, team_b_id, score_a, score_b, "
                "winner_team_id, status) VALUES (1, %s, %s, 2, 1, %s, 'final')", (a, b, a))
    sdb.execute("INSERT INTO lan_bracket (bracket, mkey, stage, slot, team_a_id, team_b_id, "
                "score_a, score_b, winner_team_id, status) "
                "VALUES ('upper', 'GF', 'F', 1, %s, %s, 2, 0, %s, 'final')", (a, b, a))


def _text(resp):
    assert resp.status_code == 200, resp.text[:400]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", resp.text))


def _nav(resp):
    """The header's Event menu, where the event-weekend pages are listed once drawn."""
    return re.search(r'>Event</summary>.*?</details>', resp.text, re.S).group(0)


def test_only_the_running_editions_schedule_counts_as_drawn(sdb, field):
    _old_event(sdb)
    assert not event_field.schedule_drawn()
    a, b = field["staff"][:2]
    sdb.execute("INSERT INTO lan_schedule (round, team_a_id, team_b_id, status) "
                "VALUES (1, %s, %s, 'pending')", (a, b))
    assert event_field.schedule_drawn()


@pytest.mark.parametrize("path", HELD)
def test_no_schedule_shows_a_placeholder_and_no_old_results(client, sdb, field, path):
    _old_event(sdb)
    text = _text(client.get(path))
    assert PLACEHOLDER.get(path, OTHER) in text
    assert "Old approved" not in text
    assert "Old pending" not in text


def test_no_schedule_drops_the_event_weekend_row_for_the_public(client, sdb, field):
    _old_event(sdb)
    page = client.get("/teams").text
    assert '<nav class="site-event"' not in page
    for path in HELD + ["/seeds", "/checkin", "/mapskip", "/stations", "/watch"]:
        assert f'href="http://testserver{path}"' not in page
    assert 'href="http://testserver/teams"' in page  # control: the header rendered


def test_a_drawn_schedule_brings_the_pages_and_the_nav_back(client, sdb, field, monkeypatch):
    monkeypatch.setattr(seeding, "reveal_schedule", lambda *a: True)
    sched.materialize_matches()
    r = client.get("/schedule")
    text = _text(r)
    assert "once the event schedule is set" not in text and "drawn once registration closes" not in text
    assert "Staff 1" in text
    for path in HELD:
        assert f'href="http://testserver{path}"' in _nav(r)
    assert "drawn once registration closes" not in _text(client.get("/bracket"))


def test_staff_still_get_the_working_page(client, sdb, field, monkeypatch):
    _old_event(sdb)
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    r = client.get("/schedule")
    text = _text(r)
    assert "drawn once registration closes" not in text
    assert "the public sees a placeholder here" in text
    # No event row before the draw, for staff too; /admin reaches these pages.
    assert 'class="site-event"' not in r.text


def test_staff_pages_render_with_no_schedule(client, fake_db):
    fake_db.add("FROM lan_schedule m JOIN lan_teams t ON t.id = m.team_a_id", None)
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": 1, "label": "nein"}])
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", None)
    fake_db.add("FROM lan_admin_audit ORDER BY", [])
    fake_db.add("COUNT(*) AS n FROM lan_admin_audit", {"n": 0})
    sign_in(client, 1)
    r = client.get("/admin/audit-log")
    assert r.status_code == 200, r.text[:400]
    assert 'class="site-event"' not in r.text and 'class="site-nav"' in r.text


def test_seed_ballots_are_read_for_the_running_edition_only(sdb, field):
    old = sdb.query_one("SELECT id FROM lan_teams WHERE name='Old approved'")["id"]
    other = sdb.query_one("SELECT id FROM lan_teams WHERE name='Old pending'")["id"]
    seeding.save_ballot(old, {other: 1})
    assert seeding.get_all_ballots() == {}
    seeding.save_ballot(field["approved"], {field["staff"][0]: 1})
    assert set(seeding.get_all_ballots()) == {field["approved"]}


def test_map_skip_ballots_are_read_for_the_running_edition_only(sdb, field):
    from app import mapskip
    sdb.conn.execute("CREATE TABLE lan_map_skip_ballots (voting_team_id INTEGER, skip_map TEXT)")
    old = sdb.query_one("SELECT id FROM lan_teams WHERE name='Old approved'")["id"]
    sdb.execute("INSERT INTO lan_map_skip_ballots VALUES (%s, 'dod_anzio')", (old,))
    assert mapskip.get_all_ballots() == {}
    sdb.execute("INSERT INTO lan_map_skip_ballots VALUES (%s, 'dod_avalanche')", (field["approved"],))
    assert mapskip.get_all_ballots() == {field["approved"]: "dod_avalanche"}


# The rest of the event-weekend pages are held the same way. The two votes and
# the check-in desk come before the draw, so each opens when staff open it.
HELD_TOO = {"/stations": OTHER, "/watch": OTHER,
            "/checkin": "Staff open check-in when the event starts.",
            "/seeds": "Captains vote here before the draw, once staff open the poll.",
            "/mapskip": "Captains vote here before the draw, once staff open the poll."}


@pytest.fixture
def map_ballots(sdb):
    sdb.conn.execute("CREATE TABLE lan_map_skip_ballots (voting_team_id INTEGER, skip_map TEXT)")
    sdb.conn.execute("CREATE TABLE lan_streams (id INTEGER, edition TEXT, label TEXT, url TEXT, "
                     "caster TEXT, live INTEGER, sort_order INTEGER)")


@pytest.mark.parametrize("path", sorted(HELD_TOO))
def test_the_other_event_pages_are_held_too(client, sdb, field, map_ballots, path):
    _old_event(sdb)
    r = client.get(path)
    text = _text(r)
    assert HELD_TOO[path] in text
    assert "Old approved" not in text and "Ballots in" not in text and "Tune In" not in text
    assert re.findall(r"<h1[^>]*>([^<]+)</h1>", r.text.split("<main", 1)[1])  # one plain heading


@pytest.mark.parametrize("path", sorted(HELD_TOO))
def test_staff_get_the_other_event_pages_before_the_draw(client, sdb, field, map_ballots, monkeypatch, path):
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    # Staff are always signed in; the staff shell reads who is signed in.
    monkeypatch.setattr(auth, "current_identity", lambda request: None)
    sign_in(client, 1)
    assert HELD_TOO[path] not in _text(client.get(path))


@pytest.mark.parametrize("setting, path, label", [
    ("poll_open", "/seeds", "Seeding"),
    ("map_skip_poll_open", "/mapskip", "Map-skip vote"),
    ("checkin_open:" + NEW, "/checkin", "Check-in"),
])
def test_an_open_vote_or_desk_opens_its_page_and_lists_it(client, sdb, field, map_ballots, edition,
                                                         setting, path, label):
    teams_page = client.get("/teams")
    assert f'href="http://testserver{path}"' not in teams_page.text
    seeding.set_setting(setting, "1")
    assert HELD_TOO[path] not in _text(client.get(path))
    nav = _nav(client.get("/teams"))
    assert f'href="http://testserver{path}">{label}</a>' in nav
    assert 'href="http://testserver/stations"' not in nav  # only what is open, not the weekend row


def test_the_map_skip_vote_counts_the_rounds_this_field_plays(client, sdb, field, map_ballots):
    seeding.set_setting("map_skip_poll_open", "1")
    text = _text(client.get("/mapskip"))
    assert "Saturday runs only 6 matches" not in text
    assert re.search(r"The group stage plays \d+ rounds, one map each", text)
