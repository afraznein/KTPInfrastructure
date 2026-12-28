"""A staff action lands back at the thing acted on with one line saying what it did,
and a refused one offers the way back to the page it came from."""
import html
import json
import re
from dataclasses import replace

import pytest

import test_team_registration as tr
from app import bracket, home_feed, registration
from app import schedule as sched
from app.routes import admin_routes
from conftest import session_of
from test_dropped_team_and_format_fit import play_groups, weekend  # noqa: F401  (fixtures)
from test_event_tables_per_edition import NEW, lite, running  # noqa: F401  (fixtures)
from test_team_registration import cfg, sdb  # noqa: F401  (fixtures)
from test_watch_match_under_way import FRI, SAT
from test_watch_match_under_way import weekend as drawn  # noqa: F401  (fixture)

HTML = {"accept": "text/html"}


def _go(client, path, **data):
    """(where a staff form lands, the line the page then shows)."""
    r = client.post(path, data=data, headers=HTML, follow_redirects=False)
    assert r.status_code == 303, r.text
    where = r.headers["location"]
    page = client.get(where.split("#")[0], headers=HTML)
    said = re.search(r'<p[^>]*class="ev-result ev-result--stay[^>]*>(.*?)</p>', page.text, re.S)
    anchor = where.partition("#")[2]
    assert not anchor or f'id="{anchor}"' in page.text, anchor
    return where.replace("http://testserver", ""), html.unescape(said.group(1)) if said else None


# ── schedule and bracket ─────────────────────────────────────────────────
def test_a_score_says_what_was_saved_at_its_round(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    m = w.match(2)
    score = {"match_id": str(m["id"]), "score_a": "5", "score_b": "2"}
    assert _go(w.client, "/schedule/report", **score) == (
        "/schedule#round-2", f"Saved. Round 2: {m['a_name']} 5–2 {m['b_name']}.")
    logged = "SELECT COUNT(*) AS n FROM lan_result_audit"
    before = w.lite.query_one(logged)["n"]
    where, said = _go(w.client, "/schedule/report", **score)
    assert (where, said) == ("/schedule#round-2", "Nothing changed: that score was already 5–2.")
    assert w.lite.query_one(logged)["n"] == before


def test_a_server_a_map_and_a_forfeit_name_the_match(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    m = w.match(2)
    pair = f"{m['a_name']} v {m['b_name']}"
    ref = str(m["id"])
    assert _go(w.client, "/admin/schedule/station", match_id=ref, station="2") == (
        "/schedule#round-2", f"Round 2: {pair} is on Server 2.")
    assert _go(w.client, "/admin/schedule/station", match_id=ref, station="") == (
        "/schedule#round-2", f"Round 2: {pair} has no server now.")
    where, said = _go(w.client, "/admin/schedule/forfeit", match_id=ref, winner="b", kind="noshow")
    assert where == "/schedule#round-2" and said == f"Saved. Round 2: no-show, {m['b_name']} wins."


def test_a_series_score_lands_on_the_series_in_the_view_it_came_from(weekend):  # noqa: F811
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    assert "Bracket drawn" in _go(w.client, "/admin/bracket/generate")[1]
    row = w.lite.query_one("SELECT mkey FROM lan_bracket WHERE team_a_id IS NOT NULL "
                           "AND team_b_id IS NOT NULL ORDER BY id LIMIT 1")
    need = bracket.wins_for(next(m for m in bracket.active_matches() if m["key"] == row["mkey"])["best_of"])
    data = {"mkey": row["mkey"], "score_a": str(need), "score_b": "0"}
    where, said = _go(w.client, "/bracket/report", **data)
    assert where == f"/bracket#bkt-{row['mkey']}"
    assert said.startswith(f"Saved {bracket.BY_KEY[row['mkey']]['label']}: ") and f" {need}–0 " in said
    # The tree is hidden on a phone, so a form in the phone list comes back to the list.
    assert _go(w.client, "/bracket/report", seen="list", **data)[0] == f"/bracket#bkt-list-{row['mkey']}"


# ── moving a round ───────────────────────────────────────────────────────
def _times():
    return sched.round_times(plan=sched.slot_plan())


def test_a_round_moved_into_the_next_one_says_so(weekend):  # noqa: F811
    w = weekend.at(FRI, "18:00")
    before = _times()
    start, end = sched.label_span(before[1])
    _where, said = _go(w.client, "/admin/schedule/round-time", round="1",
                       start=f"{(start + 30) // 60 % 24}:{(start + 30) % 60:02d}")
    second = before[2].split(" – ")[0]
    assert f"Round 2 still starts {second}, before Round 1 ends." in said
    assert _times()[2] == before[2]


def test_the_tick_moves_the_later_rounds_that_day_and_logs_each(weekend):  # noqa: F811
    w = weekend.at(FRI, "18:00")
    before = _times()
    start = sched.label_span(before[1])[0]
    _where, said = _go(w.client, "/admin/schedule/round-time", round="1", later="1",
                       start=f"{(start + 30) // 60 % 24}:{(start + 30) % 60:02d}")
    after = _times()
    moved = [r for r in before if after[r] != before[r]]
    assert 1 in moved and len(moved) > 1 and "moved by 30 minutes later too" in said, said
    for r in moved:
        assert sched.label_span(after[r])[0] - sched.label_span(before[r])[0] == 30
    # Another day's rounds stay where they were.
    assert set(moved) == {r for r in before if w_day(r) == w_day(1)}
    logged = w.lite.conn.execute("SELECT target FROM lan_admin_audit WHERE action='schedule_round_time'")
    assert sorted(t for (t,) in logged) == sorted(f"round:{r}" for r in moved)


def w_day(rnd):
    from app.routes import schedule_routes
    return schedule_routes._round_event_days().get(rnd)


# ── the smaller staff pages ──────────────────────────────────────────────
def test_servers_and_awards_each_say_a_line(weekend):  # noqa: F811
    c = weekend.at(FRI, "20:00").client
    where, said = _go(c, "/admin/station/add", label="Server Nine")
    assert where.startswith("/stations#server-") and said == "Added Server Nine."
    sid = where.rpartition("-")[2]
    assert _go(c, "/admin/station/delete", station_id=sid)[1] == "Deleted Server Nine."
    assert "already gone" in _go(c, "/admin/station/delete", station_id=sid)[1]
    where, said = _go(c, "/admin/awards/add", title="Loudest Player")
    assert said.startswith("Added Loudest Player.")
    aid = where.rpartition("-")[2]
    assert _go(c, "/admin/awards/toggle", award_id=aid)[1] == "Voting on Loudest Player is open."


def test_the_desk_says_who_and_how_many_are_here(weekend):  # noqa: F811
    c, lite = weekend.at(FRI, "20:00").client, weekend.lite  # noqa: F811
    for table in ("lan_teams", "lan_players"):
        have = {row[1] for row in lite.conn.execute(f"PRAGMA table_info({table})")}
        if "checked_in_at" not in have:
            lite.conn.execute(f"ALTER TABLE {table} ADD COLUMN checked_in_at TEXT")
    team = lite.query_one("SELECT id, name FROM lan_teams ORDER BY id LIMIT 1")
    ids = [lite.insert("lan_players", team_id=team["id"], edition=NEW, display_name=n) for n in ("ana", "bo")]
    assert _go(c, "/admin/checkin/player", player_id=str(ids[0])) == (
        f"/checkin#team-{team['id']}", f"Checked in ana ({team['name']}, 1 of 2).")
    assert "2 of 2). Everyone is here" in _go(c, "/admin/checkin/player", player_id=str(ids[1]))[1]


def test_publishing_says_what_is_public(weekend):  # noqa: F811
    c = weekend.at(FRI, "20:00").client
    form = {"flag": "stats_published", "publish": "1"}
    assert _go(c, "/admin/publish", **form)[1] == "Saved: the player stats are public now."
    assert _go(c, "/admin/publish", **form)[1] == "Nothing changed: the player stats are already public."


# ── the field ────────────────────────────────────────────────────────────
@pytest.fixture
def staff(client, sdb, cfg, monkeypatch):  # noqa: F811
    cfg(team_cap=1)
    monkeypatch.setattr(admin_routes, "settings", replace(admin_routes.settings, edition=tr.NEW))
    tr.sign_in(client, tr.ADMIN)
    return client


def _said(client):
    return session_of(client)[admin_routes.ROSTERS_RESULT]["text"]


def test_roster_actions_say_what_they_did(staff, sdb):  # noqa: F811
    tr.post(staff, "/admin/team/add", name="Late Entry")
    assert _said(staff) == "Added Late Entry. It has no players yet."
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    tr.post(staff, "/admin/player/add", team_id=str(tid), display_name="ana", steam_id=tr.STEAM_B)
    assert _said(staff) == "Added ana."
    pid = sdb.one("SELECT id FROM lan_players")["id"]
    r = tr.post(staff, "/admin/player/edit", player_id=str(pid), display_name="bo")
    assert _said(staff) == "ana is now bo." and r.headers["location"].endswith(f"#team-{tid}")
    tr.post(staff, "/admin/player/edit", player_id=str(pid), display_name="bo")
    assert _said(staff) == "Nothing changed: the alias is already bo."


def test_a_team_past_the_cap_is_added_with_a_warning(staff, sdb):  # noqa: F811
    tr.post(staff, "/admin/team/add", name="First")
    tr.post(staff, "/admin/team/add", name="Second")
    assert "That makes 2 teams against a cap of 1." in _said(staff)
    assert sdb.count("lan_teams") == 2


def test_the_public_count_never_reads_over_the_cap(staff, monkeypatch):
    monkeypatch.setattr(home_feed, "_listed_teams", lambda: [])
    monkeypatch.setattr(home_feed, "_news", lambda: [])
    monkeypatch.setattr(registration, "pending_count", lambda: 0)
    for name in ("First", "Second"):
        tr.post(staff, "/admin/team/add", name=name)
    assert (home_feed.build()["taken"], home_feed.build()["left"]) == (1, 0)


# ── a refusal ────────────────────────────────────────────────────────────
def _refused(client, referer):
    tr.post(client, "/admin/team/add", name="Alpha")
    return client.post("/admin/team/add", data={"name": "Alpha"},
                       headers={**HTML, "referer": referer}, follow_redirects=False)


def test_a_refused_staff_form_links_back_to_its_page(staff):
    r = _refused(staff, "http://testserver/admin/rosters")
    said = html.unescape(r.text)
    assert r.status_code == 400 and "Nothing was changed." in said
    assert re.search(r'href="/admin/rosters">Go back to Rosters<', said)
    assert f"already exists in {tr.NEW}." not in said


def test_a_refusal_never_links_to_another_site(staff):
    r = _refused(staff, "https://elsewhere.example/admin/rosters")
    assert r.status_code == 400 and "elsewhere.example" not in r.text and "Go back to" not in r.text


def test_a_script_still_gets_the_refusal_as_json(staff):
    tr.post(staff, "/admin/team/add", name="Alpha")
    r = staff.post("/admin/team/add", data={"name": "Alpha"}, headers={"accept": "application/json"})
    assert r.status_code == 400 and "already exists" in json.loads(r.text)["detail"]
