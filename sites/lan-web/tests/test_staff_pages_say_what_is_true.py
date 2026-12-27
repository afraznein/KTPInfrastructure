"""Staff pages offer only what can be used, and say what was odd about what was saved."""
import datetime
import html
import io
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

import test_registration_terms as rt
from app import admin_runsheet, awards, config, mapskip, veto
from app.routes import checkin_routes, extras_routes, terms_routes
from app.standings import compute_standings
from conftest import sign_in
from test_checkin_and_watch import ME, desk  # noqa: F401  (fixture)
from test_dropped_team_and_format_fit import play_groups, weekend  # noqa: F401  (fixtures)
from test_event_tables_per_edition import NEW, lite, running  # noqa: F401  (fixtures)
from test_gallery_upload_rules import STAFF, _png, photo_dir, staff  # noqa: F401  (fixtures)
from test_registration_terms import store  # noqa: F401  (fixture)
from test_team_registration import cfg, sdb  # noqa: F401  (fixtures)
from test_watch_match_under_way import FRI, SAT
from test_watch_match_under_way import weekend as drawn  # noqa: F401  (fixture)

APP = Path(__file__).resolve().parents[1] / "app"
HTML = {"accept": "text/html"}


def _text(page):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page.split("</nav>", 1)[1])))


# ── playoffs ─────────────────────────────────────────────────────────────
def test_a_series_without_two_teams_offers_no_staff_controls(weekend):  # noqa: F811
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    before = w.client.get("/bracket").text
    assert "/bracket/report" not in before and "/admin/bracket/station" not in before
    w.post("/admin/bracket/generate")
    ready = {r["mkey"] for r in w.lite.query_all(
        "SELECT mkey FROM lan_bracket WHERE team_a_id IS NOT NULL AND team_b_id IS NOT NULL")}
    waiting = {r["mkey"] for r in w.lite.query_all("SELECT mkey FROM lan_bracket")} - ready
    page = w.client.get("/bracket").text
    offered = set(re.findall(r'action="[^"]*(?:/bracket/report|/admin/bracket/station)">\s*'
                             r'<input type="hidden" name="mkey" value="([^"]+)"', page))
    assert ready and waiting and offered == ready


def test_the_playoffs_page_is_headed_playoffs(weekend):  # noqa: F811
    heads = [re.search(r"<h1[^>]*>([^<]+)</h1>", weekend.client.get(p).text).group(1)
             for p in ("/bracket", "/schedule")]
    assert heads == ["Playoffs", "Schedule"]


def test_the_veto_tells_staff_whose_turn_it_is(weekend, monkeypatch):  # noqa: F811
    monkeypatch.setattr(veto, "pool_maps", lambda: ["dod_anzio", "dod_flash", "dod_donner", "dod_harrington"])
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    w.post("/admin/bracket/generate")
    key = w.lite.query_one("SELECT mkey FROM lan_bracket WHERE team_a_id IS NOT NULL "
                           "AND team_b_id IS NOT NULL ORDER BY id LIMIT 1")["mkey"]
    page = w.client.get(f"/veto/{key}").text
    head = _text("</nav>" + re.search(r'<div class="vt-turn.*?</h2>', page, re.S).group(0))
    assert "Your turn" not in head and re.search(r"\w+ \((top|lower) seed\) to ban a map", head)


# ── run sheet ────────────────────────────────────────────────────────────
def _sheet(**kw):
    base = dict(reg={}, teams=8, pending=0, unpaid=0, checkin_open=False, not_checked_in=0,
                skip_poll_open=False, skip_map=None, seed_poll_open=False, seeds_locked=False, matches=[],
                bracket_rows=[], champion=None, placements_set=False, stats_published=False,
                awards_published=False)
    return [s["key"] for s in admin_runsheet.build(**{**base, **kw})]


def test_the_map_skip_step_goes_when_no_map_can_be_skipped():
    assert "mapskip" not in _sheet(every_map_played=True)
    assert "mapskip" in _sheet(every_map_played=False)
    # A vote somebody opened still needs closing, whatever the pool says now.
    assert "mapskip" in _sheet(every_map_played=True, skip_poll_open=True)


@pytest.mark.parametrize("spare", [0, 1])
def test_the_map_skip_page_offers_the_vote_only_with_a_map_to_skip(weekend, monkeypatch, spare):  # noqa: F811
    from app.routes import mappoll_routes
    pool = [f"dod_map{n}" for n in range(mappoll_routes._group_rounds() + spare)]
    monkeypatch.setattr(mapskip, "pool_maps", lambda: pool)
    weekend.lite.conn.execute("CREATE TABLE lan_map_skip_ballots (voting_team_id INTEGER, skip_map TEXT)")
    c = weekend.at(FRI, "20:00").client
    assert ("/admin/mappoll/open" in c.get("/mapskip").text) is bool(spare)
    assert ("Map-skip poll" in c.get("/admin").text.split('class="run-sheet"')[1].split("</ol>")[0]) is bool(spare)


def test_the_run_sheet_drops_the_hidden_pages_line_once_drawn(weekend):  # noqa: F811
    page = _text(weekend.at(FRI, "20:00").client.get("/admin").text)
    assert "Run sheet" in page and "until the schedule is drawn" not in page


def test_a_flagged_group_score_is_named_by_its_round(weekend, monkeypatch):  # noqa: F811
    from app import result_flags
    m = weekend.at(FRI, "20:00").match(2)
    monkeypatch.setattr(result_flags, "open_flags", lambda: [
        {"id": 1, "scope": "schedule", "ref": str(m["id"]), "score_a": 1, "score_b": 0, "note": "",
         "flagged_by": "7", "flagged_name": "cap", "created_at": ""}])
    line = _text("</nav>" + weekend.client.get("/admin").text.split('class="needs-flag"')[1].split("</li>")[0])
    assert "Round 2 , " in line and "Group match" not in line


# ── standings and awards ─────────────────────────────────────────────────
def _final(a, b, sa, sb):
    return {"team_a_id": a, "team_b_id": b, "score_a": sa, "score_b": sb, "status": "final"}


def test_standings_say_what_split_two_level_teams():
    teams = [{"id": i, "name": f"T{i}", "seed": i} for i in range(1, 5)]
    rows = compute_standings(teams, [_final(2, 1, 1, 0), _final(1, 3, 9, 0), _final(4, 2, 2, 1), _final(3, 4, 3, 1)])
    said = {r["team"]["id"]: (r["over"]["team"]["id"], r["over"]["on"]) if r["over"] else None for r in rows}
    order = [r["team"]["id"] for r in rows]
    assert len({r["wins"] for r in rows}) == 1, "control: all four are level"
    assert said[order[-1]] is None and said[order[0]] == (order[1], "differential")
    two = compute_standings(teams[:3], [_final(2, 1, 1, 0), _final(1, 3, 9, 0), _final(3, 2, 0, 1)])
    assert [r["over"] for r in two] == [None] * 3, "nobody is level, so nothing to explain"
    assert [r["over"] for r in compute_standings(teams, [])] == [None] * 4, "nobody has played"


def test_the_standings_table_shows_the_reason(weekend):  # noqa: F811
    play_groups(weekend.at(SAT, "18:00"))
    page = _text(weekend.client.get("/schedule").text.split(">Standings</h3>")[1].join(["</nav>", ""]))
    assert re.search(r"above .+? on (head-to-head|Buchholz|differential|seed)", page)


@pytest.mark.parametrize("is_open,votes,tied", [(0, (3, 3, 1), True), (1, (3, 3, 1), False), (0, (4, 3, 3), False)])
def test_a_closed_award_with_a_tie_says_staff_decide(weekend, monkeypatch, is_open, votes, tied):  # noqa: F811
    monkeypatch.setattr(awards, "all_awards", lambda: [
        {"id": 1, "slug": "mvp", "title": "MVP", "kind": "player", "is_open": is_open}])
    monkeypatch.setattr(awards, "targets", lambda kind: [])
    monkeypatch.setattr(awards, "my_votes", lambda voter: {})
    monkeypatch.setattr(awards, "total_votes", lambda aid: sum(votes))
    monkeypatch.setattr(awards, "results", lambda a: [
        {"label": n, "votes": v} for n, v in zip(("rifle", "smoke", "nade"), votes)])
    page = _text(weekend.at(FRI, "20:00").client.get("/awards").text)
    assert ("Tied: rifle, smoke. Staff decide." in page) is tied


# ── servers and streams ──────────────────────────────────────────────────
def _count(w, table):
    return w.lite.query_one(f"SELECT COUNT(*) AS n FROM {table}")["n"]


@pytest.mark.parametrize("data,why", [
    ({"url": "twitch.tv/lan", "sort_order": "1"}, "A stream link must start with https://."),
    ({"url": "https://twitch.tv/lan", "sort_order": "first"}, "Order must be a whole number")])
def test_a_bad_stream_is_refused_with_the_form_as_typed(weekend, data, why):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    data = dict(data, label="Main & stage", caster="nein")
    r = w.client.post("/admin/stream/add", data=data, headers=HTML, follow_redirects=False)
    assert r.status_code == 400 and why in r.text and _count(w, "lan_streams") == 0
    assert 'value="Main &amp; stage"' in r.text and f'value="{data["url"]}"' in r.text
    w.lite.insert("lan_streams", edition=NEW, label="Old", url="https://a.b/", live=0, sort_order=1)
    sid = w.lite.query_one("SELECT id FROM lan_streams")["id"]
    r = w.client.post("/admin/stream/edit", data=dict(data, stream_id=str(sid)), headers=HTML, follow_redirects=False)
    assert r.status_code == 400 and f'id="st-url-{sid}" name="url" value="{data["url"]}"' in r.text
    assert w.lite.query_one("SELECT url FROM lan_streams")["url"] == "https://a.b/"


def test_a_second_server_of_one_name_is_asked_about_then_allowed(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    w.lite.insert("lan_stations", edition=NEW, label="Server 1", status="idle", sort_order=1)
    data = {"label": "server 1", "connect": "10.0.0.2:27015", "sort_order": "2"}
    r = w.client.post("/admin/station/add", data=data, headers=HTML, follow_redirects=False)
    assert r.status_code == 409 and "There is already a server called server 1" in r.text
    assert _count(w, "lan_stations") == 1
    form = re.search(r'class="staff-ask".*?</form>', r.text, re.S).group(0)
    again = dict(re.findall(r'name="(\w+)" value="([^"]*)"', form))
    assert again == dict(data, confirmed="1")
    assert w.client.post("/admin/station/add", data=again, follow_redirects=False).status_code == 303
    assert _count(w, "lan_stations") == 2
    # Saving one of the twins at a round change asks nothing: its name is not new.
    twin = w.lite.query_one("SELECT id FROM lan_stations ORDER BY id DESC LIMIT 1")["id"]
    r = w.client.post("/admin/station/edit", data={"station_id": twin, "label": "server 1", "status": "live"},
                      follow_redirects=False)
    assert r.status_code == 303


# ── edition and terms ────────────────────────────────────────────────────
def test_terms_that_contradict_are_saved_with_what_to_check(client, store):  # noqa: F811
    store.editions[rt.ED] = rt.row(ends_on=datetime.date(2027, 6, 13))
    sign_in(client, rt.MASTER)
    # The stand-in keeps no writes, so it already holds what this save stores; only the fee is new.
    rt.put(store, "roster_max", "3")
    rt.put(store, "closes", "2027-07-01T12:00:00-04:00")
    r = client.post("/admin/terms/registration", follow_redirects=False,
                    data={"roster_max": "3", "closes": "2027-07-01 12:00", "entry_fee": "$40"})
    assert r.status_code == 303 and rt.settings_writes(store)
    page = html.unescape(client.get("/admin/terms", headers=HTML).text)
    assert "Saved. Check: roster max 3 is below the 6 a team needs; registration closes after the event's last day." in page
    rt.put(store, "roster_max", "8")
    rt.put(store, "closes", "none")
    client.post("/admin/terms/registration", follow_redirects=False,
                data={"roster_max": "8", "closes": "none", "entry_fee": "$45"})
    assert "Check:" not in client.get("/admin/terms", headers=HTML).text


def test_an_odd_edition_record_names_each_oddity(store):  # noqa: F811
    store.editions[rt.ED] = rt.row(ends_on=datetime.date(2027, 6, 13))
    new = {"rosters_lock_at": datetime.datetime(2027, 6, 20), "server_count": 99, "map_pool": "dod_anzio"}
    assert terms_routes._odd_edition(new, "dod_anzio DOD_ANZIO") == [
        "rosters lock after the event's last day", "99 servers is a lot for one event",
        "the map pool holds only one map", "dod_anzio was listed more than once and is kept once"]
    fine = {"rosters_lock_at": datetime.datetime(2027, 6, 10), "server_count": 6, "map_pool": "dod_anzio,dod_flash"}
    assert terms_routes._odd_edition(fine, "dod_anzio\ndod_flash") == []


# ── check-in and photos ──────────────────────────────────────────────────
@pytest.mark.parametrize("approved,labelled", [(None, True), ("2027-06-01", False)])
def test_the_desk_marks_a_team_not_approved_yet(client, desk, monkeypatch, approved, labelled):  # noqa: F811
    monkeypatch.setattr(checkin_routes, "draft_pool_on", lambda: False)
    desk.add("SELECT id, name, tag, checked_in_at", [
        {"id": 3, "name": "Tourist", "tag": "", "checked_in_at": None, "registered_by": "9", "approved_at": approved}])
    desk.add("FROM lan_players WHERE team_id=%s", [
        {"id": 7, "display_name": "rifle", "is_captain": 1, "checked_in_at": None}])
    desk.add("SELECT v FROM lan_settings", {"v": "1"})
    desk.add("FROM lan_schedule m JOIN lan_teams t", {"1": 1})
    desk.add("FROM lan_", None)
    sign_in(client, ME)
    page = client.get("/checkin").text
    assert "Tourist" in page and ("not approved yet" in page) is labelled


def test_several_photos_go_up_in_one_press_and_a_bad_one_is_named(client, fake_db, photo_dir, staff):  # noqa: F811
    fake_db.add("FROM lan_", None)
    sign_in(client, STAFF)
    png = _png()
    r = client.post("/gallery/upload", files=[("file", ("one.png", png)), ("file", ("notes.txt", b"hi")),
                                              ("file", ("two.png", png))], follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/gallery")
    assert len([1 for sql, _ in fake_db.writes if sql.startswith("INSERT INTO lan_photos")]) == 2
    from conftest import session_of
    said = session_of(client)[extras_routes.PHOTO_RESULT]
    assert said["ok"] is False and said["text"].startswith("Posted 2 photos. Not posted: notes.txt: ")


def test_the_photo_form_takes_several_and_cannot_be_pressed_twice():
    tpl = (APP / "templates" / "gallery.html").read_text(encoding="utf-8")
    form = re.search(r'<form[^>]*id="photoform"[^>]*>.*?</form>', tpl, re.S).group(0)
    assert "data-disable-on-submit" in form.split(">")[0] and re.search(r'type="file"[^>]*\bmultiple\b', form)


# ── header and the staff log ─────────────────────────────────────────────
def test_the_header_names_the_edition_from_its_record(client, store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2027"))
    store.editions["philly-2027"] = rt.row(name="Philly Spring Open")
    head = client.get("/rules").text.split('class="site-nav"', 1)[1].split("</nav>")[0]
    assert re.search(r'class="site-brand".*?</span> Philly Spring Open</a>', head, re.S)
    archive = re.findall(r">(Philly [^<]+)</a>", head.split("Archive</summary>")[1])
    assert archive == ["Philly Spring Open", "Philly 2026", "Philly 2025"]


def test_on_a_phone_a_result_row_keeps_its_undo_on_screen(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    m = w.match(1)
    for a, b in (("5", "2"), ("4", "2")):
        w.post("/schedule/report", match_id=str(m["id"]), score_a=a, score_b=b)
    row = w.client.get("/admin/audit-log?view=results").text.split("<tbody>")[1].split("</tr>")[0]
    assert re.search(r'Undo<span class="log-to"> to 5–2</span></button>', row)
    css = (APP / "static" / "site.css").read_text(encoding="utf-8")
    phone = css[css.index("table.log-results"):]
    assert "table.log-results tr { display: flex; flex-wrap: wrap;" in phone and ".log-undo { order:" in phone


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_confirmation_names_the_team_picked_not_its_number():
    js = (APP / "static" / "confirm.js").read_text(encoding="utf-8")
    run = """
let on = {}, said; global.document = {addEventListener: (n, f) => on[n] = f};
global.window = {confirm: m => { said = m; return true; }};
%s
const pick = {value: "12", selectedOptions: [{getAttribute: n => n === "data-name" ? "Lima Beans" : null}]};
const at = {"data-confirm": "Move rifle to {team_id} as {side}?", "data-confirm-fill": ""};
on.submit({preventDefault() {}, target: {getAttribute: n => n in at ? at[n] : null, hasAttribute: n => n in at,
  elements: {team_id: pick, side: {value: "axis"}}, querySelectorAll: () => []}});
console.log(said);""" % js
    out = subprocess.run(["node", "-"], input=run.encode(), capture_output=True, timeout=60)
    assert out.stdout.decode().strip() == "Move rifle to Lima Beans as axis?", out.stderr.decode()[-300:]
    for name in ("admin_rosters.html", "admin_free_agents.html"):
        tpl = (APP / "templates" / name).read_text(encoding="utf-8")
        assert re.search(r'data-confirm="[^"]*\{team_id\}[^"]*" data-confirm-fill>', tpl) and 'data-name="{{' in tpl
