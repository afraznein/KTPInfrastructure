"""Generated match reports: the publish gate, the nightly batch, and the shaping.

The gate is asserted on served bytes, and the unpublished case registers no
fake rule for either report table, so any read before the flag check fails the
test instead of passing quietly. Every identifier here is synthetic."""
import datetime as dt
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import config, match_reports, report_build, site_gate
from conftest import sign_in

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_lan_reports as batch  # noqa: E402

DID = 218890328273321984
KEY = "1900000000-KTP1"
CRASHED = "1900000002-KTP3"
SHOW = "1900000003-KTP4"
DAY = dt.date(2027, 7, 31)
EDITION = "philly-2027"
GEN = report_build.load_generator()

# Synthetic SteamIDs in both spellings the stats DB uses; none may reach output.
STEAM = {101: "STEAM_0:1:900001", 102: "0:900002", 201: "STEAM_0:0:900003",
         202: "0:900004"}
ROSTER = {
    "1:900001": {"name": "Ash", "team": "Red Squad"},
    "0:900002": {"name": "Birch", "team": "Red Squad"},
    "0:900003": {"name": "Cedar", "team": "Blue Squad"},
    "0:900004": {"name": "Dogwood", "team": "Blue Squad"},
}


def match_rows(assists=None):
    return {
        "halves": [
            {"half": 1, "map_name": "anzio", "start_time": "x", "end_time": "y", "secs": 1200},
            {"half": 2, "map_name": "anzio", "start_time": "x", "end_time": "y", "secs": 1210},
        ],
        "players": [{"player_id": pid, "team": 1 if pid < 200 else 2,
                     "steam_id": STEAM[pid], "player_name": f"ingame{pid}"} for pid in STEAM],
        "stats": [
            {"player_id": 101, "half": 1, "kills": 6, "deaths": 3, "headshots": 1,
             "team_kills": 0, "suicides": 0, "damage": 700},
            {"player_id": 102, "half": 1, "kills": 2, "deaths": 4, "headshots": 0,
             "team_kills": 1, "suicides": 0, "damage": 300},
            {"player_id": 201, "half": 1, "kills": 4, "deaths": 4, "headshots": 2,
             "team_kills": 0, "suicides": 1, "damage": 500},
            {"player_id": 202, "half": 2, "kills": 3, "deaths": 4, "headshots": 0,
             "team_kills": 0, "suicides": 0, "damage": 350},
        ],
        "statsme": [
            {"player_id": 101, "half": 1, "weapon": "garand", "shots": 40, "hits": 12,
             "headshots": 1, "damage": 700, "kills": 6},
            {"player_id": 102, "half": 1, "weapon": "thompson", "shots": 60, "hits": 15,
             "headshots": 0, "damage": 300, "kills": 3},
            {"player_id": 201, "half": 1, "weapon": "kar", "shots": 30, "hits": 9,
             "headshots": 2, "damage": 500, "kills": 4},
            {"player_id": 202, "half": 2, "weapon": "garand", "shots": 20, "hits": 5,
             "headshots": 0, "damage": 350, "kills": 3},
            {"player_id": 101, "half": 2, "weapon": "kar", "shots": 10, "hits": 0,
             "headshots": 0, "damage": 0, "kills": 0},
        ],
        "statsme2": [{"player_id": 101, "weapon": "garand", "head": 1, "chest": 4,
                      "stomach": 2, "arms": 3, "legs": 2}],
        "captures": [{"player_id": 101, "n": 2}],
        "assists": assists if assists is not None else [
            {"player_id": 102, "n": 4}, {"player_id": 201, "n": 1}],
        "breaks": [{"player_id": 202, "n": 1}],
        "recorded": [{"code": "assist"}, {"code": "cap_break"}],
        "frags": [
            {"killer_id": 101, "victim_id": 201, "n": 4, "hs": 1},
            {"killer_id": 101, "victim_id": 202, "n": 2, "hs": 0},
            {"killer_id": 201, "victim_id": 101, "n": 3, "hs": 2},
            {"killer_id": 999, "victim_id": 101, "n": 1, "hs": 0},
        ],
        "teamkills": [{"killer_id": 102, "victim_id": 101, "n": 1}],
    }


def build(rows=None, roster=None):
    return report_build.build_report(KEY, rows or match_rows(),
                                     ROSTER if roster is None else roster, GEN)


# ── shaping ─────────────────────────────────────────────────────────────
def test_report_builds_with_all_three_sections_and_no_steam_ids():
    report, summary = build()
    assert report["contract_version"] == "1.3.0"
    assert [t["display_name"] for t in report["teams"]] == ["Red Squad", "Blue Squad"]
    assert {p["name"] for p in report["players"]} == {"Ash", "Birch", "Cedar", "Dogwood"}
    assert report["weapons"] and report["duels"]
    blob = json.dumps(report)
    for steam in list(STEAM.values()) + list(ROSTER):
        assert steam not in blob
    assert "ingame" not in blob
    assert summary["fallback_names"] == []


def test_assists_come_from_the_match_record():
    report, _ = build()
    assists = {p["name"]: p["assists"] for p in report["players"]}
    assert assists == {"Ash": 0, "Birch": 4, "Cedar": 1, "Dogwood": 0}
    assert "hlstats_Events_PlayerPlayerActions" in report_build.QUERIES["assists"]
    assert "hud_" not in " ".join(report_build.QUERIES.values())


def test_sides_are_read_off_the_weapons():
    report, _ = build()
    sides = {t["team_key"]: [s["side"] for s in t["side_by_half"]] for t in report["teams"]}
    assert sides["team_a"][0] == "allies" and sides["team_b"][0] == "axis"


def test_team_kills_are_kept_apart_from_cross_team_duels():
    report, _ = build()
    tk = [d for d in report["duels"] if not d["cross_team"]]
    assert [(d["killer_name"], d["victim_name"], d["kills"]) for d in tk] == [("Birch", "Ash", 1)]
    grid = match_reports.duel_grid(report)
    assert grid["rows"] == ["Ash", "Birch"] and grid["cols"] == ["Cedar", "Dogwood"]
    assert grid["cells"][0] == [(4, 3), (2, 0)]


def test_a_rejected_alias_falls_back_and_the_match_still_builds():
    roster = dict(ROSTER)
    roster["0:900003"] = {"name": "Elo King", "team": "Blue Squad"}
    rows = match_rows()
    for p in rows["players"]:
        if p["player_id"] == 201:
            p["player_name"] = "Rating Kid"
    report, summary = build(rows, roster)
    names = {p["name"] for p in report["players"]}
    assert "Elo King" not in names and "Player 3" in names
    assert {"Ash", "Birch", "Dogwood"} <= names
    assert summary["fallback_names"] == ["player 3"]
    duel_names = {d["killer_name"] for d in report["duels"]} | {d["victim_name"] for d in report["duels"]}
    assert "Player 3" in duel_names


def test_an_unrostered_player_uses_the_in_game_name():
    roster = {k: v for k, v in ROSTER.items() if k != "0:900004"}
    report, summary = build(roster=roster)
    assert "ingame202" in {p["name"] for p in report["players"]}
    assert summary["fallback_names"] == []


def test_a_rejected_team_name_falls_back_to_a_generic_label():
    roster = {k: dict(v, team="Rating Squad") if v["team"] == "Blue Squad" else v
              for k, v in ROSTER.items()}
    report, summary = build(roster=roster)
    assert report["teams"][1]["display_name"] == "Team B"
    assert "team_b" in summary["fallback_names"]


def test_an_unfinished_half_is_refused():
    rows = match_rows()
    rows["halves"][1]["end_time"] = None
    with pytest.raises(report_build.MatchShapeError):
        build(rows)


# ── the nightly batch ───────────────────────────────────────────────────
class FakeStats:
    """The day's matches. `types` maps a match to its match_type (None for a row
    that never had one), `open` names matches with a half that never ended, and
    `live` names matches still inside the live window."""

    def __init__(self, live=(), open_halves=0, rows=None, types=None, open=()):
        self.live, self.open_halves = list(live), open_halves
        self.rows = rows or {KEY: match_rows()}
        self.types = types or {}
        self.open = set(open)
        self.reads = []

    def now(self):
        return dt.datetime(2027, 8, 1, 1, 0)

    def live_matches(self):
        return list(self.live)

    def day_matches(self, day):
        out = []
        for k in self.rows:
            t = self.types.get(k, 0)
            out.append({"match_id": k, "started": dt.datetime(2027, 7, 31, 14, 0),
                        "open_halves": 1 if k in self.open else self.open_halves,
                        "official_halves": None if t is None else int(t in batch.OFFICIAL_MATCH_TYPES) * 2,
                        "match_types": None if t is None else str(t)})
        return out

    def match_rows(self, match_id):
        self.reads.append(match_id)
        return self.rows[match_id]


@pytest.fixture
def ktp_lan(fake_db):
    fake_db.batch = None
    fake_db.add("FROM lan_players p JOIN lan_teams t", [
        {"id": n, "steam_id": "STEAM_0:" + k if k.startswith("1:") else k,
         "display_name": v["name"], "team": v["team"]}
        for n, (k, v) in enumerate(ROSTER.items(), start=1)])
    fake_db.add("FROM lan_player_aliases", [])
    fake_db.add("FROM lan_report_batches WHERE edition", lambda p: fake_db.batch)
    fake_db.add("SELECT id, name FROM lan_teams WHERE edition=%s", [])
    fake_db.add("FROM lan_schedule WHERE edition=%s", [])
    fake_db.add("FROM lan_bracket WHERE edition=%s", [])
    fake_db.add("FROM lan_result_audit WHERE edition=%s", [])
    fake_db.add("SELECT NOW() AS now", {"now": dt.datetime(2027, 8, 1, 1, 0)})
    fake_db.scope = []
    fake_db.add("FROM lan_report_scope WHERE edition=%s AND by_staff=1", lambda p: fake_db.scope)
    return fake_db


def scope_rows(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_report_scope")]


def test_the_batch_refuses_while_a_match_is_live(ktp_lan):
    stats = FakeStats(live=[KEY])
    with pytest.raises(batch.Refused, match="live"):
        batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert stats.reads == [] and ktp_lan.txns == []


def test_an_unfinished_match_is_held_and_the_rest_of_the_night_builds(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), CRASHED: match_rows()}, open=[CRASHED])
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert [r["match_key"] for r in built["reports"]] == [KEY]
    assert [(h["match_key"], h["reason"]) for h in built["held"]] == [(CRASHED, "unfinished")]
    assert stats.reads == [KEY] and built["failed"] == []
    assert scope_rows(ktp_lan) == [(EDITION, CRASHED, 0, DAY, "hold", "unfinished", "a half has no end time")]


def test_a_crashed_half_that_still_looks_live_blocks_until_it_is_excluded(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), CRASHED: match_rows()}, open=[CRASHED],
                      live=[CRASHED])
    with pytest.raises(batch.Refused, match=f"still live: {CRASHED}.*--exclude"):
        batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert ktp_lan.txns == []
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN,
                            exclude=[CRASHED])
    assert [r["match_key"] for r in built["reports"]] == [KEY]
    assert [(h["match_key"], h["reason"]) for h in built["held"]] == [(CRASHED, "excluded")]
    assert scope_rows(ktp_lan) == [(EDITION, CRASHED, 1, DAY, "hold", "excluded", "--exclude")]


def test_excluding_one_match_does_not_unblock_another_live_one(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), CRASHED: match_rows()}, live=[KEY, CRASHED])
    with pytest.raises(batch.Refused, match=f"still live: {KEY};"):
        batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN,
                        exclude=[CRASHED])
    assert ktp_lan.txns == []


@pytest.mark.parametrize("match_type", [1, 2, 3, 5, None])
def test_only_an_official_ktp_match_gets_a_report(ktp_lan, match_type):
    stats = FakeStats(rows={KEY: match_rows(), SHOW: match_rows()}, types={SHOW: match_type})
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert [r["match_key"] for r in built["reports"]] == [KEY]
    [held] = built["held"]
    assert (held["match_key"], held["reason"]) == (SHOW, "match_type") and "--include" in held["detail"]
    assert stats.reads == [KEY]


def test_an_overtime_ktpot_match_gets_an_official_report(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), SHOW: match_rows()}, types={SHOW: 4})
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert sorted(r["match_key"] for r in built["reports"]) == sorted([KEY, SHOW])
    assert all(r["official"] == 1 for r in built["reports"])
    assert built["held"] == []


def test_the_allowlist_is_the_leagues_official_set():
    assert batch.OFFICIAL_MATCH_TYPES == (0, 4)


def test_a_non_official_match_builds_once_it_is_included_and_stays_included(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), SHOW: match_rows()}, types={SHOW: 1})
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN,
                            include=[SHOW])
    assert sorted(r["match_key"] for r in built["reports"]) == sorted([KEY, SHOW])
    assert built["held"] == []
    assert scope_rows(ktp_lan) == [(EDITION, SHOW, 1, DAY, "include", "included", "--include")]
    # a later run without the flag reads the remembered decision
    ktp_lan.scope = [{"match_key": SHOW, "decision": "include"}]
    again = batch.run_build(stats, DAY, EDITION, rerun=True, dry_run=True, generator=GEN)
    assert sorted(r["match_key"] for r in again["reports"]) == sorted([KEY, SHOW])


def test_an_excluded_match_stays_held_on_later_runs_until_included(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), SHOW: match_rows()})
    ktp_lan.scope = [{"match_key": SHOW, "decision": "hold"}]
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=True, generator=GEN)
    assert [r["match_key"] for r in built["reports"]] == [KEY]
    assert [(h["match_key"], h["reason"]) for h in built["held"]] == [(SHOW, "excluded")]
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=True, generator=GEN,
                            include=[SHOW])
    assert sorted(r["match_key"] for r in built["reports"]) == sorted([KEY, SHOW])


def test_an_included_match_with_an_unfinished_half_is_still_held(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), SHOW: match_rows()}, types={SHOW: 1}, open=[SHOW])
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=True, generator=GEN,
                            include=[SHOW])
    assert [(h["match_key"], h["reason"]) for h in built["held"]] == [(SHOW, "unfinished")]


def test_the_same_match_cannot_be_excluded_and_included_at_once(ktp_lan):
    with pytest.raises(batch.Refused, match="both --exclude and --include"):
        batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN,
                        exclude=[KEY], include=[KEY])
    assert ktp_lan.txns == []


def test_a_night_with_only_held_matches_is_recorded_not_refused(ktp_lan):
    stats = FakeStats(rows={SHOW: match_rows()}, types={SHOW: 1})
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert built["reports"] == [] and len(built["held"]) == 1
    assert len(ktp_lan.txns) == 1 and scope_rows(ktp_lan)[0][1] == SHOW


def test_each_build_rewrites_the_days_own_holds_and_keeps_staff_decisions(ktp_lan):
    stats = FakeStats(rows={KEY: match_rows(), CRASHED: match_rows()}, open=[CRASHED])
    batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    [delete] = [(s, p) for s, p in ktp_lan.writes if s.startswith("DELETE FROM lan_report_scope")]
    assert delete == ("DELETE FROM lan_report_scope WHERE edition=%s AND day=%s AND by_staff=0",
                      (EDITION, DAY))
    order = [s.split(" (")[0].split(" WHERE")[0] for s in ktp_lan.txns[0]]
    assert order.index("DELETE FROM lan_report_scope") < len(order) - 1
    assert order[-1] == "INSERT INTO lan_report_scope"


def test_the_day_query_allowlists_the_official_type_by_name():
    seen = []

    class Conn:
        def cursor(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=()):
            seen.append(" ".join(sql.split()))

        def fetchall(self):
            return []

    batch.StatsSource(Conn()).day_matches(DAY)
    assert "SUM(match_type IN (0, 4)) AS official_halves" in seen[0]
    assert "NOT IN" not in seen[0]


def test_the_cli_takes_exclude_and_include(ktp_lan, monkeypatch, capsys):
    stats = FakeStats(rows={KEY: match_rows(), CRASHED: match_rows(), SHOW: match_rows()},
                      open=[CRASHED], live=[CRASHED], types={SHOW: 1})
    monkeypatch.setattr(batch, "stats_connect", lambda: None)
    monkeypatch.setattr(batch, "StatsSource", lambda conn: stats)
    monkeypatch.setattr(batch.report_build, "load_generator", lambda: GEN)
    assert batch.main(["build", "--day", str(DAY), "--edition", EDITION]) == 2
    assert "refused: still live" in capsys.readouterr().out
    code = batch.main(["build", "--day", str(DAY), "--edition", EDITION, "--dry-run",
                       "--exclude", CRASHED])
    out = capsys.readouterr().out
    assert code == 0 and "would write 1 report(s)" in out
    assert f"HELD {CRASHED}: held by staff" in out and f"HELD {SHOW}: not an official .ktp/.ktpOT match" in out
    assert ktp_lan.writes == []


def test_the_batch_is_idempotent_and_replaces_the_whole_day(ktp_lan):
    batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    first = list(ktp_lan.writes)
    assert len(ktp_lan.txns) == 1
    statements = ktp_lan.txns[0]
    assert statements[0].startswith("INSERT INTO lan_report_batches")
    assert "released_at=NULL" in statements[0]
    assert statements[1].startswith("DELETE FROM lan_match_reports WHERE edition")
    assert statements[2].startswith("INSERT INTO lan_match_reports")

    ktp_lan.batch = {"edition": EDITION, "day": DAY, "released_at": "2027-07-31 23:00:00"}
    with pytest.raises(batch.Refused, match="--rerun"):
        batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert len(ktp_lan.txns) == 1

    batch.run_build(FakeStats(), DAY, EDITION, rerun=True, dry_run=False, generator=GEN)
    assert len(ktp_lan.txns) == 2
    assert ktp_lan.writes[len(first):] == first
    payload = first[2][1][7]
    assert json.loads(payload)["match"]["match_id"] == KEY
    for steam in STEAM.values():
        assert steam not in payload


def test_dry_run_writes_nothing(ktp_lan):
    built = batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=True, generator=GEN)
    assert len(built["reports"]) == 1 and ktp_lan.writes == []


def test_one_bad_match_does_not_sink_the_batch(ktp_lan):
    broken = match_rows()
    broken["players"] = [p for p in broken["players"] if p["team"] == 1]
    stats = FakeStats(rows={KEY: match_rows(), "1900000001-KTP2": broken})
    built = batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    assert [r["match_key"] for r in built["reports"]] == [KEY]
    assert [f["match_key"] for f in built["failed"]] == ["1900000001-KTP2"]
    [failed] = json.loads(ktp_lan.writes[0][1][3])
    assert failed["match_key"] == "1900000001-KTP2" and "both team slots" in failed["reason"]


def test_release_needs_a_name(ktp_lan):
    ktp_lan.batch = {"edition": EDITION, "day": DAY, "released_at": None}
    with pytest.raises(batch.Refused, match="--by"):
        batch.release(EDITION, DAY, "  ")
    batch.release(EDITION, DAY, "staff")
    assert ktp_lan.writes[-1][0].startswith("UPDATE lan_report_batches SET released_at=CURRENT_TIMESTAMP")


def test_withdraw_refuses_a_day_with_no_batch(ktp_lan):
    with pytest.raises(batch.Refused, match="no batch"):
        batch.withdraw(EDITION, DAY)
    assert ktp_lan.writes == []
    ktp_lan.batch = {"edition": EDITION, "day": DAY, "released_at": "x"}
    batch.withdraw(EDITION, DAY)
    assert ktp_lan.writes[-1][0].startswith("UPDATE lan_report_batches SET released_at=NULL")


# ── the pages and their gate ────────────────────────────────────────────
URLS = ["/reports/", f"/reports/{KEY}/", f"/reports/{KEY}/weapons/", f"/reports/{KEY}/duels/"]


@pytest.fixture
def pages(fake_db):
    report, _ = build()
    fake_db.flags = {}
    fake_db.admins = []
    fake_db.released = None
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_settings WHERE k",
                lambda p: {"v": fake_db.flags[p[0]]} if p[0] in fake_db.flags else None)

    def row(params, sql_released):
        if fake_db.released is None and sql_released:
            return None
        return {"match_key": KEY, "edition": EDITION, "day": DAY, "map_name": "dod_anzio",
                "team_a": "Red Squad", "team_b": "Blue Squad", "contract_version": "1.3.0",
                "payload": json.dumps(report), "released_at": fake_db.released}

    fake_db.report_rule = row
    return fake_db


def arm_report_tables(fdb):
    fdb.add("WHERE r.match_key=%s AND b.released_at IS NOT NULL", lambda p: fdb.report_rule(p, True))
    fdb.add("WHERE r.match_key=%s", lambda p: fdb.report_rule(p, False))
    fdb.add("WHERE 1=1 AND b.released_at IS NOT NULL",
            lambda p: [] if fdb.released is None else [fdb.report_rule(p, False)])
    fdb.add("WHERE 1=1 ORDER BY", lambda p: [fdb.report_rule(p, False)])


@pytest.mark.parametrize("url", URLS[1:])
def test_published_and_released_reports_are_public(client, pages, url):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    response = client.get(url)
    assert response.status_code == 200
    assert "Red Squad" in response.text
    assert "Staff preview" not in response.text
    assert response.headers["cache-control"] == "private, no-store"


def test_section_pages_carry_their_section(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    assert "Head to head" in client.get(f"/reports/{KEY}/duels/").text
    assert "Head / Chest" in client.get(f"/reports/{KEY}/weapons/").text
    box = client.get(f"/reports/{KEY}/").text
    assert "Dogwood" in box and "+3" in box


def test_published_but_unreleased_is_hidden_from_the_public(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    assert client.get(f"/reports/{KEY}/").status_code == 404
    index = client.get("/reports/")
    assert index.status_code == 200 and "Red Squad" not in index.text


def test_staff_preview_unpublished_and_unreleased(client, pages):
    arm_report_tables(pages)
    pages.admins = [{"discord_id": DID, "label": "staff"}]
    sign_in(client, DID)
    response = client.get(f"/reports/{KEY}/")
    assert response.status_code == 200
    assert "Staff preview" in response.text and "Ash" in response.text
    assert "unreleased" in client.get("/reports/").text


HELD_ROW = {"match_key": CRASHED, "day": DAY, "reason": "unfinished",
            "detail": "a half has no end time", "by_staff": 0}


def test_staff_see_the_held_list_and_the_public_never_do(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    pages.add("FROM lan_report_scope WHERE edition=%s AND decision='hold'", [HELD_ROW])
    public = client.get("/reports/").text
    assert "Red Squad" in public                       # control: the page rendered
    assert CRASHED not in public and "Held from the batch" not in public
    pages.admins = [{"discord_id": DID}]
    sign_in(client, DID)
    staff = client.get("/reports/").text
    assert "Held from the batch" in staff and CRASHED in staff and "unfinished half" in staff


def test_the_public_page_does_not_even_read_the_held_list(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"

    reads = []
    # Recorded, not raised: the read swallows errors so a missing table cannot break the page.
    pages.add("FROM lan_report_scope", lambda p: reads.append(p) or [HELD_ROW])
    page = client.get("/reports/")
    assert page.status_code == 200 and reads == [] and CRASHED not in page.text


def test_status_lists_what_is_held(ktp_lan, capsys):
    ktp_lan.rules.insert(0, ("FROM lan_report_batches WHERE edition=%s ORDER BY day", []))
    ktp_lan.add("FROM lan_report_scope WHERE edition=%s AND decision='hold'", [HELD_ROW])
    assert batch.main(["status", "--edition", EDITION]) == 0
    assert f"HELD {DAY}  {CRASHED}  unfinished (batch): a half has no end time" in capsys.readouterr().out


def test_unknown_report_is_404(client, pages):
    arm_report_tables(pages)
    pages.flags["stats_published"] = "1"
    pages.released = "2027-07-31 23:00:00"
    pages.report_rule = lambda p, released: None
    assert client.get("/reports/1900000009-KTP9/").status_code == 404


def test_report_routes_are_app_routes_not_site_files():
    from app.main import app
    assert app.url_path_for("match_reports_index") == "/reports/"
    for name, suffix in (("match_report_box", ""), ("match_report_weapons", "weapons/"),
                         ("match_report_duels", "duels/")):
        assert app.url_path_for(name, match_key=KEY) == f"/reports/{KEY}/{suffix}"


# ── the site gate follows LAN_EDITION ───────────────────────────────────
PAGE = """<!doctype html><html><head></head><body data-stats="on" data-edition="{ed}">
<script id="editions" type="application/json">{{"editions":{{"{ed}":{{"statsPublished":true}}}}}}</script>
<script id="lan-data" type="application/json">{{"x":1}}</script></body></html>"""


def test_the_site_gate_governs_the_configured_edition(monkeypatch):
    monkeypatch.setattr(site_gate, "settings", replace(config.settings, edition=EDITION))
    assert site_gate.gated_edition() == EDITION
    stripped = site_gate.withhold(PAGE.format(ed=EDITION))
    assert 'id="lan-data"' not in stripped and 'data-stats="off"' in stripped
    other = site_gate.withhold(PAGE.format(ed="philly-2026"))
    assert 'data-stats="on"' in other


def test_the_site_gate_default_is_still_philly_2026(monkeypatch):
    monkeypatch.setattr(site_gate, "settings", replace(config.settings, edition="philly-2026"))
    assert 'data-stats="off"' in site_gate.withhold(PAGE.format(ed="philly-2026"))
