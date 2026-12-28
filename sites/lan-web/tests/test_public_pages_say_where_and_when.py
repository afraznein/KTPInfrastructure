"""What visitors and players read during the weekend: servers named and linked, days
on the phone bracket, counts that agree, and wording that knows registration ended."""
import datetime
import html
import re

import pytest

from app import home_feed, registration, stations, templating, terms
from conftest import sign_in
from test_checkin_and_watch import desk  # noqa: F401  (fixture)
from test_dropped_team_and_format_fit import play_groups, weekend  # noqa: F401  (fixtures)
from test_event_tables_per_edition import NEW, lite, running  # noqa: F401  (fixtures)
from test_free_agents import FA_SCHEMA
from test_home_feed import _fresh, field  # noqa: F401  (fixtures)
from test_match_views import PLAYER, event  # noqa: F401  (fixture)
from test_registration_path import upcoming  # noqa: F401  (fixture)
from test_team_registration import CAPTAIN, OTHER, cfg, register, sdb  # noqa: F401
import test_team_registration as tr
from test_watch_match_under_way import FRI, SAT
from test_watch_match_under_way import weekend as drawn  # noqa: F401  (fixture)


def _text(r):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text.split("</nav>", 1)[1])))


# ── servers ──────────────────────────────────────────────────────────────
def test_the_schedule_names_the_server_and_links_to_it(client, event):
    r = client.get("/schedule")
    row = r.text[r.text.index('id="match-7"'):]
    assert re.search(r'<a href="[^"]*/stations#srv-4">Server 4</a>', row[:row.index("</tr>")])
    row = r.text[r.text.index('id="match-9"'):]
    assert "Server not set yet" in row[:row.index("</tr>")]


def test_the_next_match_links_to_its_server(client, event):
    sign_in(client, PLAYER)
    block = client.get("/schedule").text.split('class="next-match"', 1)[1].split("</aside>")[0]
    assert re.search(r'<a href="[^"]*/stations#srv-4">Server 4</a>', block)


def test_the_servers_page_shows_the_match_each_server_was_given(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    m = w.match(1)
    w.server(m, 2)
    for n, now in ((1, None), (2, None), (3, "Warm-up night")):
        w.lite.insert("lan_stations", edition=NEW, label=f"Server {n}", now_playing=now, status="idle",
                      sort_order=n, connect=None)
    w.post("/admin/publish", flag="schedule_sat_published", publish="1")
    cards = dict(re.findall(r'id="srv-(\d)">.*?class="stn-now[^>]*>(.*?)</div>',
                            w.client.get("/stations").text, re.S))
    assert cards["2"] == f"Round 1: {m['a_name']} v {m['b_name']}"
    assert "no match assigned" in cards["1"] and cards["3"] == "Warm-up night"
    w.result(m)
    page = w.client.get("/stations").text
    assert f"Round 1: {m['a_name']}" not in page


def test_a_pairing_staff_have_not_released_stays_off_the_board(monkeypatch):
    from app import schedule as sched
    monkeypatch.setattr(sched, "get_matches", lambda: [
        {"id": 1, "round": 1, "station": 1, "status": "pending", "a_name": "A", "b_name": "B"}])
    assert stations.assigned({"schedule": True}) == {1: "Round 1: A v B"}
    assert stations.assigned({"schedule": False}) == {}


@pytest.mark.parametrize("label,place,n", [("Server 3", 1, 3), ("Main stage", 2, 2), ("KTP LAN 2027 #5", 1, 5)])
def test_a_server_row_answers_to_the_number_in_its_name(label, place, n):
    assert stations.number({"label": label}, place) == n


def test_the_phone_bracket_names_the_day_of_every_round(weekend):  # noqa: F811
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    w.post("/admin/bracket/generate")
    page = w.client.get("/bracket").text
    heads = re.findall(r"<h4>(.*?)</h4>", page[page.index('class="bkt-list"'):page.index('id="bkt-show"')])
    timed = [h for h in heads if "·" in h]
    assert len(timed) > 3 and all(re.search(r"· \w+day \d", h) for h in timed), timed


# ── registration over ────────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/registration", "/register", "/free-agents"])
def test_registration_switched_off_with_teams_in_reads_as_closed(client, sdb, upcoming, path):
    tr.sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    upcoming(registration_enabled=False)
    tr.sign_in(client, OTHER, "someone")
    if path == "/free-agents":
        sdb.conn.executescript(FA_SCHEMA)
    said = _text(client.get(path))
    assert "not open yet" not in said
    assert "Registration is closed. Ask in the WSDoD Discord about late changes." in said


def test_tags_print_as_the_team_typed_them(client, event):
    said = _text(client.get("/team/101"))
    assert "Team 1 T1" in said and "[T1]" not in said


def test_a_player_reads_the_same_invite_count_as_the_captain(client, sdb, cfg):
    cfg()
    tr.sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name) VALUES (?, ?, ?, ?)",
                (tr.NEW, tid, OTHER, "mate"))
    sdb.execute("INSERT INTO lan_invites (edition, team_id, token_hash, label) VALUES (?, ?, ?, ?)",
                (tr.NEW, tid, "x" * 64, "waiting"))
    assert "· 1 invited" in _text(client.get("/register"))
    tr.sign_in(client, OTHER, "mate")
    said = _text(client.get("/register"))
    assert "· 1 invited" in said and "waiting" not in re.findall(r'class="nm">([^<]*)<', said)


# ── check-in ─────────────────────────────────────────────────────────────
def test_the_board_says_when_a_checked_in_team_is_not_all_here(client, desk):  # noqa: F811
    desk.add("SELECT id, name, tag, checked_in_at, registered_by, approved_at FROM lan_teams WHERE",
             [{"id": 3, "name": "Tourist", "tag": "", "checked_in_at": "2027-06-12 18:00:00"}])
    desk.add("SELECT id, display_name, is_captain, is_sub, checked_in_at FROM lan_players WHERE team_id",
             [{"id": 7, "display_name": "rifle", "is_captain": 1, "checked_in_at": "2027-06-12 18:00:00"},
              {"id": 8, "display_name": "bar", "is_captain": 0, "checked_in_at": None}])
    desk.add("SELECT checked_in_at FROM lan_players WHERE id", {"checked_in_at": "2027-06-12 18:00:00"})
    desk.add("SELECT v FROM lan_settings", {"v": "1"})
    desk.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    assert "CHECKED IN , 1 of 2 here" in _text(client.get("/checkin"))


# ── what the home page is told ───────────────────────────────────────────
@pytest.mark.parametrize("now,is_open,want", [
    ("2027-06-01T12:00:00+00:00", True, ("register", "registration")),
    ("2027-06-01T12:00:00+00:00", False, ("", "field")),
    ("2027-07-16T16:00:00+00:00", False, ("event", "group")),
    ("2027-07-18T16:00:00+00:00", False, ("event", "playoffs")),
    ("2027-07-20T12:00:00+00:00", False, ("results", "done")),
])
def test_the_feed_says_where_the_event_stands(monkeypatch, cfg, now, is_open, want):
    cfg(registration_enabled=is_open)
    ed = terms.Edition(key="x", starts_on=datetime.date(2027, 7, 16), ends_on=datetime.date(2027, 7, 18),
                       timezone="America/New_York")
    monkeypatch.setattr(terms, "edition_record", lambda *a, **k: ed)
    monkeypatch.setattr(registration, "event_starts_at", lambda: registration._starts_at(ed))
    monkeypatch.setattr(registration, "status", lambda: {"open": is_open})
    monkeypatch.setattr(templating, "registration_enabled", lambda: is_open)
    said = home_feed._now(datetime.datetime.fromisoformat(now))
    assert said == {"registration_open": is_open, "phase": want[0], "stage": want[1]}


def test_the_feed_carries_it_and_an_unreadable_state_is_unknown(client, sdb, field, monkeypatch):  # noqa: F811
    assert client.get("/api/home").json()["registration_open"] is True
    monkeypatch.setattr(registration, "status", lambda: 1 / 0)
    home_feed.forget()
    j = client.get("/api/home").json()
    assert j["taken"] == 3 and j["registration_open"] is None and j["stage"] is None
