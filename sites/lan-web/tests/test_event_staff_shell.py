"""Staff see the event-day pages inside the staff shell, their tools first; the
public page is the same page it was. The check-in desk leads with the one
thing pressed first, and the draft-pool tool shows only when staff turn it on."""
import re

import pytest

from app import auth, seeding
from app import schedule as sched
from conftest import sign_in

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)

STAFF = 218890328273321984
PAGES = {"/checkin": "Check-in", "/seeds": "Seeds", "/stations": "Servers", "/placements": "Placements"}


@pytest.fixture
def drawn(sdb, field, map_ballots, monkeypatch):
    from app import registration
    monkeypatch.setattr(registration, "min_roster", lambda: 0)
    monkeypatch.setattr(seeding, "reveal_schedule", lambda *a: True)
    sdb.conn.execute("CREATE TABLE lan_stations (id INTEGER PRIMARY KEY, edition TEXT, label TEXT, "
                     "connect TEXT, password TEXT, now_playing TEXT, status TEXT, sort_order INTEGER)")
    sdb.execute("INSERT INTO lan_stations (edition, label, connect, password, now_playing, status, sort_order) "
                "VALUES (%s, 'Server 1', '10.0.0.1:27015', 'pw', 'A v B', 'live', 1)", (NEW,))
    sdb.conn.execute("CREATE TABLE lan_admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER, "
                     "actor_name TEXT, action TEXT, target TEXT, old_value TEXT, new_value TEXT, "
                     "at TEXT DEFAULT CURRENT_TIMESTAMP)")
    sched.materialize_matches()
    return sdb


@pytest.fixture
def staff(client, monkeypatch):
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    monkeypatch.setattr(auth, "current_identity", lambda request: None)
    sign_in(client, STAFF)


def _main(html):
    return html[html.index('<div class="staff-main">'):]


def _actions(html):
    return re.findall(r'<form[^>]*action="http://testserver([^"?#]+)', html)


@pytest.mark.parametrize("path", sorted(PAGES))
def test_staff_get_the_page_inside_the_shell_with_their_tools_first(client, drawn, staff, path):
    seeding.set_setting("checkin_open:" + NEW, "1")
    r = client.get(path)
    assert r.status_code == 200, r.text[:400]
    assert 'class="staff-shell"' in r.text
    side = r.text[r.text.index('<nav class="staffnav"'):r.text.index("</nav>", r.text.index('<nav class="staffnav"'))]
    assert f'aria-current="page">{PAGES[path]}</a>' in side
    assert _actions(_main(r.text))[0].startswith("/admin/")
    assert re.findall(r"<h1[^>]*>([^<]+)</h1>", r.text) == [PAGES[path]]


@pytest.mark.parametrize("path", sorted(PAGES))
def test_the_public_page_has_no_shell(client, drawn, path):
    seeding.set_setting("checkin_open:" + NEW, "1")
    seeding.set_setting("poll_open", "1")
    r = client.get(path)
    assert r.status_code == 200
    assert "staff-shell" not in r.text and "staffnav" not in r.text
    assert not any(a.startswith("/admin/") for a in _actions(r.text))


def test_rostered_staff_still_check_themselves_in(client, drawn, staff, monkeypatch):
    seeding.set_setting("checkin_open:" + NEW, "1")
    me = drawn.query_one("SELECT id, team_id FROM lan_players WHERE display_name LIKE 'captain%' LIMIT 1")
    monkeypatch.setattr(auth, "current_identity", lambda request: {
        "player_id": me["id"], "team_id": me["team_id"], "display_name": "Nein", "team_name": "Staff 1",
        "is_captain": False, "discord_id": STAFF})
    page = _main(client.get("/checkin").text)
    assert "/checkin/me" in _actions(page)
    drawn.execute("UPDATE lan_players SET checked_in_at='2027-06-11 13:00:00' WHERE id=%s", (me["id"],))
    page = _main(client.get("/checkin").text)
    assert "You checked in at" in page and "set for the whole event" not in page


def _btn_main(html):
    """Buttons styled as the page's one main action: `btn` with no variant."""
    return re.findall(r'class="btn"', html)


def test_a_closed_desk_leads_with_open_and_it_is_the_only_main_button(client, drawn, staff):
    page = _main(client.get("/checkin").text)
    acts = _actions(page)
    assert acts[0] == "/admin/checkin/open"
    assert page.index("/admin/checkin/open") < page.index("/admin/checkin/player")
    assert len(_btn_main(page)) == 1
    assert "Closed. Players cannot check themselves in; you still can." in page


def test_an_open_desk_has_no_main_button_and_one_control_per_player(client, drawn, field, staff):
    seeding.set_setting("checkin_open:" + NEW, "1")
    players = [p for p in drawn.query_all("SELECT id, team_id, display_name FROM lan_players WHERE edition=%s", (NEW,))
               if p["team_id"] in field["public"]]
    drawn.execute("UPDATE lan_players SET checked_in_at='2027-06-11 13:00:00' WHERE id=%s", (players[0]["id"],))
    page = _main(client.get("/checkin").text)
    assert _btn_main(page) == []
    assert _actions(page).count("/admin/checkin/player") == len(players) > 0
    for p in players:
        assert len(re.findall(rf'name="player_id" value="{p["id"]}"', page)) == 1
    name = players[0]["display_name"]
    assert len(re.findall(rf">\s*✓ {re.escape(name)}", page)) == 1
    assert page.count(name) == 3  # the button text, its label and its undo question; no second list
    assert "<style" not in page
    assert "STAFF" not in re.sub(r"<[^>]+>", "", page)
    assert "Open. 1 of" in page


def test_the_draft_pool_tool_is_off_until_staff_turn_it_on(client, drawn, staff):
    seeding.set_setting("checkin_open:" + NEW, "1")
    off = client.get("/checkin").text
    assert 'id="ci-copy"' not in off and "/admin/checkin.csv" not in off
    assert "Turn on the draft pool" in off
    r = client.post("/admin/checkin/draft-pool", data={"on": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/checkin#desk-tools")
    assert seeding.get_setting("draft_pool:" + NEW) == "1"
    on = client.get("/checkin").text
    assert "Turn off the draft pool" in on and "/admin/checkin.csv" not in on  # nobody in yet: nothing to copy
    first = drawn.query_one("SELECT id FROM lan_players WHERE edition=%s LIMIT 1", (NEW,))["id"]
    drawn.execute("UPDATE lan_players SET checked_in_at='2027-06-11 13:00:00' WHERE id=%s", (first,))
    assert 'id="ci-copy"' in client.get("/checkin").text
    client.post("/admin/checkin/draft-pool", data={"on": "0"})
    assert seeding.get_setting("draft_pool:" + NEW) == "0"
    assert 'id="ci-copy"' not in client.get("/checkin").text


def test_the_draft_pool_switch_is_per_edition(drawn, edition):
    from app.routes import checkin_routes
    seeding.set_setting("draft_pool:" + NEW, "1")
    assert checkin_routes.draft_pool_on()
    edition("philly-2028")
    assert not checkin_routes.draft_pool_on()
