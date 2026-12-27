"""Each report is tied to the schedule or bracket row it was, and staff can see
each night's batch state: the matches it could not build and the names it
replaced. Every identifier here is synthetic."""
import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

from conftest import sign_in
from test_match_reports import (DAY, DID, EDITION, GEN, KEY, ROSTER, FakeStats,
                                arm_report_tables, match_rows)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_lan_reports as batch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RED, BLUE, GREEN = 11, 12, 13
TEAMS = [{"id": RED, "name": "Red Squad"}, {"id": BLUE, "name": "Blue Squad"},
         {"id": GREEN, "name": "Green Squad"}]
SAT = dt.datetime(2027, 7, 31, 15, 0)
SUN = dt.date(2027, 8, 1)


def sched(id_, a, b, status="final", reported_at=SAT, round_=3):
    return {"id": id_, "round": round_, "team_a_id": a, "team_b_id": b, "status": status,
            "reported_at": reported_at}


def brk(id_, a, b, status="final", stage="QF", slot=1):
    return {"id": id_, "mkey": f"{stage}{slot}", "bracket": "upper", "stage": stage, "slot": slot,
            "team_a_id": a, "team_b_id": b, "status": status}


def entry(at, new="final", prev="pending", action="report"):
    return {"action": action, "prev_status": prev, "new_status": new, "created_at": at}


def fx(schedule=(), bracket=(), results=None, shift=dt.timedelta(0)):
    return {"teams": {batch._team_key(t["name"]): t["id"] for t in TEAMS},
            "schedule": list(schedule), "bracket": list(bracket), "results": results or {}, "shift": shift}


NAMES = {"team_a": "Red Squad", "team_b": "Blue Squad"}


def sat(clock):
    h, m = map(int, clock.split(":"))
    return dt.datetime(2027, 7, 31, h, m)


# ── matching a report to its game ───────────────────────────────────────
def test_the_one_group_game_between_the_two_teams_is_linked_either_way_round():
    found, why = batch.link(NAMES, SAT, fx([sched(7, BLUE, RED), sched(8, RED, GREEN)]))
    assert found[0] == "schedule" and found[1]["id"] == 7 and why is None
    assert batch.link_label(found) == "group round 3"


def test_a_playoff_series_is_linked_to_its_bracket_row():
    found, _ = batch.link(NAMES, SAT, fx(bracket=[brk(4, RED, BLUE, stage="SF", slot=2)]))
    assert found[0] == "bracket" and found[1]["id"] == 4
    assert batch.link_label(found) == "upper SF2"


# Round 3 at noon and the Play-in at 7:30 the same evening, both already final.
TWICE = {("schedule", "7"): [entry(sat("13:05"))],
         ("bracket", "PI1"): [entry(sat("20:20"), new="live"), entry(sat("21:15"), prev="live")]}


@pytest.mark.parametrize("start,kind", [("12:04", "schedule"), ("19:33", "bracket"), ("20:25", "bracket")])
def test_two_games_on_one_day_are_told_apart_by_when_each_was_played(start, kind):
    pair = fx([sched(7, RED, BLUE)], [brk(4, RED, BLUE, stage="PI")], TWICE)
    found, why = batch.link(NAMES, sat(start), pair)
    assert (found[0], why) == (kind, None)


def test_the_play_in_is_linked_before_anyone_enters_its_result():
    pair = fx([sched(7, RED, BLUE)], [brk(4, RED, BLUE, status="pending", stage="PI")],
              {("schedule", "7"): [entry(sat("13:05"))]})
    assert batch.link(NAMES, sat("12:04"), pair)[0][0] == "schedule"
    assert batch.link(NAMES, sat("19:33"), pair)[0][0] == "bracket"


def test_the_two_databases_need_not_share_a_clock():
    """The site's database on UTC, the stats one on Eastern: four hours apart."""
    utc = {k: [dict(e, created_at=e["created_at"] + dt.timedelta(hours=4)) for e in v]
           for k, v in TWICE.items()}
    games = ([sched(7, RED, BLUE)], [brk(4, RED, BLUE, stage="PI")], utc)
    assert batch.link(NAMES, sat("19:33"), fx(*games, dt.timedelta(hours=-4)))[0][0] == "bracket"
    assert batch.link(NAMES, sat("13:30"), fx(*games))[0][0] == "schedule"   # control: unshifted is wrong


def test_a_group_result_corrected_after_the_play_in_began_moves_nothing():
    log = dict(TWICE)
    log[("schedule", "7")] = [entry(sat("13:05")), entry(sat("21:40"), new="pending", prev="final", action="undo"),
                              entry(sat("21:41"))]
    pair = fx([sched(7, RED, BLUE, reported_at=sat("21:41"))], [brk(4, RED, BLUE, stage="PI")], log)
    assert batch.link(NAMES, sat("19:33"), pair)[0][0] == "bracket"
    assert batch.link(NAMES, sat("12:04"), pair)[0][0] == "schedule"


def test_a_result_taken_back_and_entered_again_around_the_match_links_to_neither_and_says_so():
    log = {("schedule", "7"): [entry(sat("11:50")), entry(sat("11:55"), new="pending", prev="final", action="undo"),
                               entry(sat("13:05"))]}
    found, why = batch.link(NAMES, sat("12:04"),
                            fx([sched(7, RED, BLUE)], [brk(4, RED, BLUE, status="pending", stage="PI")], log))
    assert found is None
    assert "met 2 times (group round 3, upper PI1)" in why and "entered more than once" in why


def test_results_from_before_a_series_changed_teams_are_not_its_own():
    log = dict(TWICE)
    log[("bracket", "PI1")] = [entry(sat("12:00")), entry(sat("12:01"), new="pending", prev="final", action="reset"),
                               *TWICE[("bracket", "PI1")]]
    pair = fx([sched(7, RED, BLUE)], [brk(4, RED, BLUE, stage="PI")], log)
    assert batch.link(NAMES, sat("19:33"), pair)[0][0] == "bracket"


@pytest.mark.parametrize("start,says", [(None, "no start time"), (sat("23:00"), "after all of them had a result")])
def test_two_games_it_cannot_tell_apart_link_to_neither_and_say_why(start, says):
    found, why = batch.link(NAMES, start, fx([sched(7, RED, BLUE)], [brk(4, RED, BLUE, stage="PI")], TWICE))
    assert found is None and says in why


def test_a_side_that_is_not_a_rostered_team_links_nothing():
    nothing = (None, None)
    assert batch.link({"team_a": "Red Squad"}, SAT, fx([sched(7, RED, BLUE)])) == nothing
    assert batch.link({"team_a": "Red Squad", "team_b": "Team B"}, SAT,
                      fx([sched(7, RED, BLUE)])) == nothing
    assert batch.link({"team_a": "Red Squad", "team_b": "Red Squad"}, SAT,
                      fx([sched(7, RED, RED)])) == nothing


def test_team_names_match_through_case_and_width():
    found, _ = batch.link({"team_a": "RED SQUAD ", "team_b": "Ｂｌｕｅ Squad"}, SAT,
                          fx([sched(7, RED, BLUE)]))
    assert found[1]["id"] == 7


def test_fixtures_are_read_for_the_reports_edition_only(fake_db):
    fake_db.add("SELECT id, name FROM lan_teams WHERE edition=%s",
                lambda p: TEAMS + [{"id": 99, "name": "red squad"}] if p == (EDITION,) else [])
    fake_db.add("FROM lan_schedule WHERE edition=%s", lambda p: [sched(7, RED, BLUE)] if p == (EDITION,) else [])
    fake_db.add("FROM lan_bracket WHERE edition=%s", lambda p: [] if p == (EDITION,) else [brk(1, RED, BLUE)])
    fake_db.add("FROM lan_result_audit WHERE edition=%s", lambda p: [
        dict(entry(SAT), scope="schedule", ref="7")] if p == (EDITION,) else [])
    got = batch.fixtures(EDITION)
    assert list(got["results"]) == [("schedule", "7")]
    assert [r["id"] for r in got["schedule"]] == [7] and got["bracket"] == []
    # two teams whose names collide once normalised name neither of them
    assert "red squad" not in got["teams"] and got["teams"]["blue squad"] == BLUE


# ── the batch stores what it found ──────────────────────────────────────
@pytest.fixture
def ktp_lan(fake_db):
    fake_db.batch = None
    fake_db.add("FROM lan_players p JOIN lan_teams t", [
        {"id": n, "steam_id": "STEAM_0:" + k if k.startswith("1:") else k,
         "display_name": v["name"], "team": v["team"]}
        for n, (k, v) in enumerate(ROSTER.items(), start=1)])
    fake_db.add("FROM lan_player_aliases", [])
    fake_db.add("FROM lan_report_batches WHERE edition", lambda p: fake_db.batch)
    fake_db.add("FROM lan_report_scope WHERE edition=%s AND by_staff=1", [])
    fake_db.add("SELECT id, name FROM lan_teams WHERE edition=%s", TEAMS)
    fake_db.add("FROM lan_schedule WHERE edition=%s", [sched(7, RED, BLUE)])
    fake_db.add("FROM lan_bracket WHERE edition=%s", [brk(4, RED, BLUE, status="pending")])
    fake_db.log = []
    fake_db.add("FROM lan_result_audit WHERE edition=%s", lambda p: fake_db.log)
    fake_db.add("SELECT NOW() AS now", {"now": dt.datetime(2027, 8, 1, 1, 0)})
    return fake_db


def report_insert(fdb):
    [(sql, params)] = [w for w in fdb.writes if w[0].startswith("INSERT INTO lan_match_reports")]
    cols = re.search(r"\((.*?)\) VALUES", sql).group(1).replace(" ", "").split(",")
    return dict(zip(cols, params))


def test_the_batch_writes_the_link_and_the_fallback_names(ktp_lan):
    batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    row = report_insert(ktp_lan)
    assert row["schedule_id"] == 7 and row["bracket_id"] is None
    assert json.loads(row["fallback_names"]) == []
    sql = [w[0] for w in ktp_lan.writes if w[0].startswith("INSERT INTO lan_match_reports")][0]
    assert "schedule_id=VALUES(schedule_id)" in sql and "fallback_names=VALUES(fallback_names)" in sql


def test_a_side_that_fell_back_is_not_linked_and_its_fallback_is_stored(ktp_lan):
    roster = {k: dict(v, team="Rating Squad") if v["team"] == "Blue Squad" else v
              for k, v in ROSTER.items()}
    built = batch.build_day(FakeStats(), DAY, EDITION, GEN, roster, fx=batch.fixtures(EDITION))
    [r] = built["reports"]
    assert r["schedule_id"] is None and r["bracket_id"] is None
    assert json.loads(r["fallback_names"]) == ["team_b"]
    assert built["summaries"][0]["link"] == "no schedule or bracket row"


def test_a_report_it_cannot_tell_apart_is_built_and_noted_for_staff(ktp_lan, monkeypatch, capsys):
    ktp_lan.log = [dict(entry(sat(at), new=new, prev=prev), scope="schedule", ref="7")
                   for at, new, prev in (("13:00", "final", "pending"), ("13:10", "pending", "final"),
                                         ("15:05", "final", "pending"))]
    built = batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert len(built["reports"]) == 1 and report_insert(ktp_lan)["schedule_id"] is None
    [note] = [p for sql, p in ktp_lan.writes if sql.startswith("INSERT INTO lan_report_scope")]
    assert note[1:6] == (KEY, 0, DAY, "unlinked", "met_twice")
    assert "group round 3" in note[6] and len(note[6]) <= 200 and len(note[4]) <= 8 and len(note[5]) <= 16
    monkeypatch.setattr(batch, "stats_connect", lambda: None)
    monkeypatch.setattr(batch, "StatsSource", lambda conn: FakeStats())
    monkeypatch.setattr(batch.report_build, "load_generator", lambda: GEN)
    batch.main(["build", "--day", str(DAY), "--edition", EDITION, "--dry-run"])
    assert "no schedule or bracket row: these teams met 2 times" in capsys.readouterr().out


def test_a_failed_match_is_stored_with_its_reason(ktp_lan):
    broken = match_rows()
    broken["players"] = [p for p in broken["players"] if p["team"] == 1]
    stats = FakeStats(rows={KEY: match_rows(), "1900000001-KTP2": broken})
    batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    [(sql, params)] = [w for w in ktp_lan.writes if w[0].startswith("INSERT INTO lan_report_batches")]
    assert json.loads(params[3]) == [{"match_key": "1900000001-KTP2",
                                      "reason": "1900000001-KTP2: both team slots need players"}]


def test_the_dry_run_prints_each_link(ktp_lan, monkeypatch, capsys):
    monkeypatch.setattr(batch, "stats_connect", lambda: None)
    monkeypatch.setattr(batch, "StatsSource", lambda conn: FakeStats())
    monkeypatch.setattr(batch.report_build, "load_generator", lambda: GEN)
    assert batch.main(["build", "--day", str(DAY), "--edition", EDITION, "--dry-run"]) == 0
    assert "-> group round 3" in capsys.readouterr().out
    assert ktp_lan.writes == []


def test_status_lists_failed_matches_in_either_stored_shape(ktp_lan, capsys):
    ktp_lan.rules.insert(0, ("FROM lan_report_batches WHERE edition=%s ORDER BY day", [
        {"day": DAY, "matches": 1, "failed": json.dumps([{"match_key": "M-NEW", "reason": "bad half"}]),
         "built_at": None, "released_at": None, "released_by": None},
        {"day": SUN, "matches": 0, "failed": json.dumps(["M-OLD"]),
         "built_at": None, "released_at": None, "released_by": None}]))
    ktp_lan.add("FROM lan_report_scope WHERE edition=%s AND decision='hold'", [])
    assert batch.main(["status", "--edition", EDITION]) == 0
    out = capsys.readouterr().out
    assert f"FAILED {DAY}  M-NEW: bad half" in out
    assert f"FAILED {SUN}  M-OLD: no reason recorded" in out


# ── staff see it on /reports/ ───────────────────────────────────────────
BATCH_ROW = {"day": DAY, "matches": 1, "built_at": None, "released_at": None, "released_by": None,
             "failed": json.dumps([{"match_key": "1900000001-KTP2", "reason": "both team slots need players"}])}


@pytest.fixture
def pages(fake_db):
    from test_match_reports import build
    report, _ = build()
    fake_db.flags = {"stats_published": "1"}
    fake_db.admins = []
    fake_db.released = "2027-07-31 23:00:00"
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_settings WHERE k",
                lambda p: {"v": fake_db.flags[p[0]]} if p[0] in fake_db.flags else None)
    fake_db.report_rule = lambda p, released: {
        "match_key": KEY, "edition": EDITION, "day": DAY, "map_name": "dod_anzio",
        "team_a": "Red Squad", "team_b": "Blue Squad", "contract_version": "1.3.0",
        "payload": json.dumps(report), "released_at": fake_db.released}
    arm_report_tables(fake_db)
    fake_db.add("FROM lan_report_scope WHERE edition=%s AND decision='hold'", [])
    return fake_db


def test_staff_see_each_batch_its_failures_and_the_fallback_names(client, pages):
    pages.add("FROM lan_report_batches WHERE edition=%s ORDER BY day", [BATCH_ROW])
    pages.add("SELECT match_key, fallback_names, schedule_id, bracket_id FROM lan_match_reports",
              [{"match_key": KEY, "fallback_names": json.dumps(["player 3"]),
                "schedule_id": None, "bracket_id": None}])
    pages.admins = [{"discord_id": DID}]
    sign_in(client, DID)
    html = client.get("/reports/").text
    assert "Batches" in html and 'data-batch="2027-07-31"' in html
    assert 'data-failed="1900000001-KTP2"' in html and "both team slots need players" in html
    assert "fallback names: player 3" in html
    assert "no schedule or bracket row" in html


def test_staff_read_which_games_an_untied_report_could_be(client, pages):
    pages.add("FROM lan_report_batches WHERE edition=%s ORDER BY day", [])
    pages.add("SELECT match_key, fallback_names, schedule_id, bracket_id FROM lan_match_reports",
              [{"match_key": KEY, "fallback_names": "[]", "schedule_id": None, "bracket_id": None}])
    pages.add("SELECT match_key, detail FROM lan_report_scope", lambda p: [
        {"match_key": KEY, "detail": "these teams met 2 times"}] if p[1] == "unlinked" else [])
    assert "these teams met" not in client.get("/reports/").text      # the public
    pages.admins = [{"discord_id": DID}]
    sign_in(client, DID)
    assert "no schedule or bracket row: these teams met 2 times" in client.get("/reports/").text


def test_a_linked_report_carries_no_unlinked_tag(client, pages):
    pages.add("FROM lan_report_batches WHERE edition=%s ORDER BY day", [])
    pages.add("SELECT match_key, fallback_names, schedule_id, bracket_id FROM lan_match_reports",
              [{"match_key": KEY, "fallback_names": "[]", "schedule_id": 7, "bracket_id": None}])
    pages.admins = [{"discord_id": DID}]
    sign_in(client, DID)
    html = client.get("/reports/").text
    assert "Red Squad" in html                                  # control: the listing rendered
    assert "data-unlinked" not in html and "data-fallback" not in html


def test_the_public_never_reads_or_sees_batch_state(client, pages):
    reads = []
    pages.add("FROM lan_report_batches WHERE edition=%s ORDER BY day",
              lambda p: reads.append(p) or [BATCH_ROW])
    pages.add("SELECT match_key, fallback_names", lambda p: reads.append(p) or [])
    html = client.get("/reports/").text
    assert "Red Squad" in html                                  # control: the listing rendered
    assert reads == [] and "Batches" not in html and "1900000001-KTP2" not in html


def test_the_page_renders_for_staff_before_the_migration(client, pages):
    def missing(p):
        raise RuntimeError("Unknown column 'fallback_names'")
    pages.add("FROM lan_report_batches WHERE edition=%s ORDER BY day", missing)
    pages.add("SELECT match_key, fallback_names", missing)
    pages.admins = [{"discord_id": DID}]
    sign_in(client, DID)
    page = client.get("/reports/")
    assert page.status_code == 200 and "Red Squad" in page.text


# ── the migration ───────────────────────────────────────────────────────
def test_the_migration_adds_nullable_links_that_clear_on_delete():
    from migrate import split_statements
    path = next((ROOT / "migrations").glob("*_report_links.sql"))
    [stmt] = [" ".join(s.split()) for s in split_statements(path.read_text(encoding="utf-8"))]
    assert stmt.startswith("ALTER TABLE lan_match_reports")
    for col in ("schedule_id INT UNSIGNED NULL", "bracket_id INT UNSIGNED NULL",
                "fallback_names JSON NULL"):
        assert f"ADD COLUMN {col}" in stmt
    assert "REFERENCES lan_schedule (id) ON DELETE SET NULL" in stmt
    assert "REFERENCES lan_bracket (id) ON DELETE SET NULL" in stmt
    assert "DROP" not in stmt.upper() and "DELETE FROM" not in stmt.upper()
