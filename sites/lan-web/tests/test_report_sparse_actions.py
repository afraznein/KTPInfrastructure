"""Assists and cap breaks come from the match record, and a stats database that
never recorded one says so instead of reporting zeros.

Every identifier here is synthetic."""
import datetime as dt
import sys
from pathlib import Path

import pytest

from app import report_build, report_stats
from test_match_reports import GEN, KEY, ROSTER, match_rows

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_lan_reports as batch  # noqa: E402

DAY = dt.date(2027, 7, 31)
EDITION = "philly-2027"


def build(recorded):
    rows = match_rows()
    rows["recorded"] = [{"code": c} for c in recorded]
    return report_build.build_report(KEY, rows, ROSTER, GEN)


def by_name(report, metric):
    return {p["name"]: p[metric] for p in report["players"]}


def test_no_query_reads_a_hud_table():
    sql = " ".join(report_build.QUERIES.values())
    assert "hud_" not in sql
    assert "hlstats_Events_PlayerPlayerActions" in report_build.QUERIES["assists"]
    assert "'assist'" in report_build.QUERIES["assists"]
    assert "hlstats_Events_PlayerActions" in report_build.QUERIES["breaks"]
    assert "'cap_break'" in report_build.QUERIES["breaks"]
    for name in ("assists", "breaks"):
        assert "match_id" in report_build.QUERIES[name] and "%s" in report_build.QUERIES[name]


def test_both_recorded_counts_them():
    report, summary = build(["assist", "cap_break"])
    assert by_name(report, "assists") == {"Ash": 0, "Birch": 4, "Cedar": 1, "Dogwood": 0}
    assert by_name(report, "cap_breaks") == {"Ash": 0, "Birch": 0, "Cedar": 0, "Dogwood": 1}
    assert summary["unrecorded"] == []


def test_an_unrecorded_action_is_unavailable_not_zero():
    report, summary = build(["cap_break"])
    assert set(by_name(report, "assists").values()) == {None}
    for p in report["players"]:
        assert p["metric_status"]["assists"]["availability"] == "unavailable"
    assert by_name(report, "cap_breaks")["Dogwood"] == 1          # control: the other still counts
    assert by_name(report, "kills")["Ash"] == 6
    assert summary["unrecorded"] == ["assists"]


def test_no_recorded_rows_at_all_reads_as_neither_recorded():
    report, summary = build([])
    assert set(by_name(report, "assists").values()) == {None}
    assert set(by_name(report, "cap_breaks").values()) == {None}
    assert summary["unrecorded"] == ["assists", "cap_breaks"]
    board = report_stats.pool([{"payload": report, "player_ids": None}])
    assert {"assists", "cap_breaks"} <= set(board["missing"])
    assert "kills" not in board["missing"]


class Conn:
    """A cursor that answers by statement and records every one it ran."""

    def __init__(self, recorded):
        self.recorded, self.seen = recorded, []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        if "%s" not in sql:
            assert params == (), "a statement without a placeholder got params"
        self.seen.append((" ".join(sql.split()), params))
        self.last = sql

    def fetchall(self):
        if self.last == report_build.RECORDED_ACTIONS:
            return [{"code": c} for c in self.recorded]
        return []


def test_the_source_asks_once_which_actions_are_recorded():
    conn = Conn(["assist"])
    source = batch.StatsSource(conn)
    first = source.match_rows(KEY)
    second = source.match_rows("1900000001-KTP2")
    asked = [s for s, _ in conn.seen if s == " ".join(report_build.RECORDED_ACTIONS.split())]
    assert len(asked) == 1
    assert first["recorded"] == second["recorded"] == [{"code": "assist"}]
    assert set(report_build.QUERIES) <= set(first)


@pytest.fixture
def ktp_lan(fake_db):
    fake_db.add("FROM lan_players p JOIN lan_teams t", [
        {"id": n, "steam_id": "STEAM_0:" + k if k.startswith("1:") else k,
         "display_name": v["name"], "team": v["team"]}
        for n, (k, v) in enumerate(ROSTER.items(), start=1)])
    fake_db.add("FROM lan_player_aliases", [])
    fake_db.add("FROM lan_report_batches WHERE edition", None)
    # the report-to-game lookup; nothing is scheduled in this fixture
    fake_db.add("SELECT id, name FROM lan_teams WHERE edition=%s", [])
    fake_db.add("FROM lan_schedule WHERE edition=%s", [])
    fake_db.add("FROM lan_bracket WHERE edition=%s", [])
    fake_db.add("FROM lan_result_audit WHERE edition=%s", [])
    fake_db.add("SELECT NOW() AS now", {"now": dt.datetime(2027, 8, 1, 1, 0)})
    fake_db.add("FROM lan_report_scope WHERE edition=%s AND by_staff=1", [])
    return fake_db


def test_the_dry_run_names_what_the_database_does_not_record(ktp_lan, monkeypatch, capsys):
    class Stats:
        def now(self):
            return dt.datetime(2027, 8, 1, 1, 0)

        def live_matches(self):
            return []

        def day_matches(self, day):
            return [{"match_id": KEY, "open_halves": 0, "official_halves": 2, "match_types": "0"}]

        def match_rows(self, match_id):
            rows = match_rows()
            rows["recorded"] = []
            return rows

    monkeypatch.setattr(batch, "stats_connect", lambda: None)
    monkeypatch.setattr(batch, "StatsSource", lambda conn: Stats())
    monkeypatch.setattr(batch.report_build, "load_generator", lambda: GEN)
    assert batch.main(["build", "--day", str(DAY), "--edition", EDITION, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would write 1 report(s)" in out
    assert "not recorded by the stats database: assists, cap_breaks" in out
    assert ktp_lan.writes == []
