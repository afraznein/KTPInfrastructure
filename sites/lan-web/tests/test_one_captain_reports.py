"""One captain's report stands: the other captain can flag it to staff and
cannot write over it, on the group schedule and in the playoffs."""
import pytest

from app import bracket, result_flags, seeding
from app import schedule as sched
from conftest import sign_in as _sign_in
from test_event_tables_per_edition import NEW, STAFF, lite, running  # noqa: F401  (fixtures)
from test_watch_match_under_way import FRI, SAT, weekend  # noqa: F401  (fixture)

CAP_A, CAP_B = 100000000000000801, 100000000000000802


def sign_in(client, who):
    client.cookies.clear()  # a session the app wrote back would shadow the new one
    _sign_in(client, who)


@pytest.fixture
def pair(weekend, monkeypatch):  # noqa: F811
    """The first match's two captains, each with a way to post as themselves."""
    w = weekend.at(FRI, "20:00")
    monkeypatch.setattr(result_flags, "tell_other_captain", lambda *a: 0)
    w.lite.conn.execute("CREATE TABLE DUAL (x)")
    w.lite.conn.execute("INSERT INTO DUAL VALUES (1)")
    w.lite.conn.execute("CREATE TABLE lan_result_flags (id INTEGER PRIMARY KEY, edition TEXT, scope TEXT, "
                        "ref TEXT, team_id INTEGER, flagged_by INTEGER, flagged_name TEXT, score_a INTEGER, "
                        "score_b INTEGER, note TEXT, created_at TEXT, resolved_at TEXT, resolved_by INTEGER)")
    m = w.match(1)
    for did, team in ((CAP_A, m["team_a_id"]), (CAP_B, m["team_b_id"])):
        w.lite.insert("lan_players", edition=NEW, team_id=team, discord_id=did, display_name=f"cap{did % 10}",
                      is_captain=1)
    w.lite.conn.execute("UPDATE lan_teams SET approved_at='2027-01-01'")
    return w


def report(w, who, mid, a, b):
    sign_in(w.client, who)
    return w.client.post("/schedule/report", data={"match_id": str(mid), "score_a": a, "score_b": b},
                         follow_redirects=False)


def series(w, who, key, a, b):
    sign_in(w.client, who)
    return w.client.post("/bracket/report", data={"mkey": key, "score_a": a, "score_b": b},
                         follow_redirects=False)


def test_the_second_captain_cannot_overwrite_and_is_pointed_at_the_flag(pair):
    w, m = pair, pair.match(1)
    assert report(w, CAP_A, m["id"], "5", "2").status_code == 303
    r = report(w, CAP_B, m["id"], "2", "5")
    assert r.status_code == 409 and "only staff can change it" in r.text and "Flag to staff" in r.text
    now = w.match(1)
    assert (now["score_a"], now["score_b"]) == (5, 2)
    assert w.lite.conn.execute("SELECT COUNT(*) FROM lan_result_audit").fetchone()[0] == 1


def test_the_second_captain_sees_no_edit_form_and_the_reporter_keeps_theirs(pair):
    w, m = pair, pair.match(1)
    row = f'<input type="hidden" name="match_id" value="{m["id"]}">'
    sign_in(w.client, CAP_B)
    assert row in w.client.get("/schedule").text                 # nothing reported yet
    report(w, CAP_A, m["id"], "5", "2")
    assert row in w.client.get("/schedule").text
    sign_in(w.client, CAP_B)
    assert row not in w.client.get("/schedule").text


def test_the_reporter_can_fix_their_own_typo_and_staff_can_fix_anything(pair):
    w, m = pair, pair.match(1)
    report(w, CAP_A, m["id"], "5", "2")
    assert report(w, CAP_A, m["id"], "4", "2").status_code == 303
    assert report(w, STAFF, m["id"], "1", "2").status_code == 303
    assert w.match(1)["score_a"] == 1
    assert report(w, CAP_A, m["id"], "4", "2").status_code == 409   # staff's score stands too


def test_two_reports_at_the_same_moment_leave_the_first_one(pair, monkeypatch):
    """The second captain's check ran before the first one's write landed."""
    w, m = pair, pair.match(1)
    real = result_flags.may_report

    def slow(scope, ref, row, *a):
        ok = real(scope, ref, row, *a)
        monkeypatch.setattr(result_flags, "may_report", real)
        sched.report_result(m["id"], 5, 2, CAP_A)
        return ok
    monkeypatch.setattr(sched, "results_locked", lambda: False)
    row = dict(w.match(1))
    monkeypatch.setattr(result_flags, "may_report", slow)
    with pytest.raises(result_flags.AlreadyReported):
        sched.report_result(m["id"], 2, 5, CAP_B)
        if result_flags.beaten_to_it("schedule", m["id"], CAP_B):
            raise result_flags.AlreadyReported("")
    assert row["score_a"] is None and w.match(1)["score_a"] == 5


@pytest.fixture
def playoffs(pair):
    w = pair
    for m in sched.get_matches():
        sign_in(w.client, STAFF)
        w.result(m, *((5, 2) if m["team_a_id"] < m["team_b_id"] else (2, 5)))
    w.at(SAT, "20:00").post("/admin/bracket/generate")
    seeding.set_setting(seeding.flag_key("schedule_sun_published"), "1")
    row = next(r for r in bracket.get_bracket() if r["team_a_id"] and r["team_b_id"]
               and bracket.active_by_key()[r["mkey"]]["best_of"] == 3)
    w.lite.conn.execute("DELETE FROM lan_players")
    for did, team in ((CAP_A, row["team_a_id"]), (CAP_B, row["team_b_id"])):
        w.lite.insert("lan_players", edition=NEW, team_id=team, discord_id=did, display_name="cap", is_captain=1)
    w.key = row["mkey"]
    return w


def standing(w):
    r = next(r for r in bracket.get_bracket() if r["mkey"] == w.key)
    return r["score_a"], r["score_b"]


def test_a_finished_series_cannot_be_overwritten_by_the_other_captain(playoffs):
    w = playoffs
    assert series(w, CAP_A, w.key, "2", "0").status_code == 303
    r = series(w, CAP_B, w.key, "0", "2")
    assert r.status_code == 409 and "Flag to staff" in r.text and standing(w) == (2, 0)
    assert "/bracket/report" not in w.client.get("/bracket").text
    assert series(w, CAP_A, w.key, "2", "1").status_code == 303


def test_a_series_in_progress_goes_on_but_a_counted_map_stays_counted(playoffs):
    w = playoffs
    assert series(w, CAP_A, w.key, "1", "0").status_code == 303
    assert series(w, CAP_B, w.key, "0", "1").status_code == 409 and standing(w) == (1, 0)
    assert series(w, CAP_B, w.key, "1", "2").status_code == 303 and standing(w) == (1, 2)
