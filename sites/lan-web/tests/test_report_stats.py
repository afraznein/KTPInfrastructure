"""The player leaderboard: pooled from released, official match reports under
the reports' own visibility rule, with no rating, and with a column shown only
where the reports carry it."""
import copy
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

from app import report_stats
from conftest import sign_in
from test_match_reports import (DAY, DID, EDITION, GEN, KEY, SHOW, FakeStats, build, ktp_lan,  # noqa: F401
                                match_rows)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_lan_reports as batch  # noqa: E402

REPORT, _ = build()


def row(report=None, key=KEY, day=DAY, ids=None, released="2027-07-31 23:00:00"):
    return {"match_key": key, "day": day, "payload": json.dumps(report or REPORT),
            "player_ids": json.dumps(ids) if ids is not None else None, "released_at": released}


def by_name(board):
    return {p["name"]: p for p in board["players"]}


def renamed(report, old, new):
    r = copy.deepcopy(report)
    for p in r["players"]:
        if p["name"] == old:
            p["name"] = new
    for w in r.get("weapons") or []:
        if w["name"] == old:
            w["name"] = new
    return r


# ── pooling ──────────────────────────────────────────────────────────────
def test_one_report_pools_to_its_own_box_score():
    board = report_stats.pool([row()])
    ash = by_name(board)["Ash"]
    src = next(p for p in REPORT["players"] if p["name"] == "Ash")
    assert (ash["matches"], ash["kills"], ash["deaths"], ash["headshots"], ash["damage_dealt"]) == (
        1, src["kills"], src["deaths"], src["headshots"], src["damage_dealt"])
    assert ash["plus_minus"] == src["kills"] - src["deaths"] and ash["team"] == "Red Squad"
    assert board["matches"] == 1


def test_two_reports_add_up_per_player():
    board = report_stats.pool([row(), row(key="m2", day=DAY + dt.timedelta(days=1))])
    ash = by_name(board)["Ash"]
    src = next(p for p in REPORT["players"] if p["name"] == "Ash")
    assert ash["matches"] == 2 and ash["kills"] == 2 * src["kills"]
    assert ash["shots"] == 2 * src["shots"] and ash["hits"] == 2 * src["hits"]
    assert ash["accuracy"] == pytest.approx(src["hits"] / src["shots"])
    assert ash["damage_per_match"] == pytest.approx(src["damage_dealt"])


def test_accuracy_is_pooled_hits_over_shots_not_a_mean_of_rates():
    second = copy.deepcopy(REPORT)
    for p in second["players"]:
        if p["name"] == "Ash":
            p["shots"], p["hits"], p["raw_accuracy"] = 150, 3, 0.02
    ash = by_name(report_stats.pool([row(), row(second, key="m2")]))["Ash"]
    assert ash["accuracy"] == pytest.approx((12 + 3) / (50 + 150))
    assert ash["accuracy"] != pytest.approx((0.24 + 0.02) / 2)


def test_a_player_who_changed_alias_is_one_row_when_the_batch_recorded_who_they_are():
    later = renamed(REPORT, "Ash", "Ashley")
    board = report_stats.pool([row(ids={"Ash": 41}), row(later, key="m2", ids={"Ashley": 41})])
    names = by_name(board)
    assert "Ash" not in names and names["Ashley"]["matches"] == 2      # newest spelling, one row


def test_without_a_recorded_id_two_names_stay_two_rows():
    later = renamed(REPORT, "Ash", "Ashley")
    names = by_name(report_stats.pool([row(), row(later, key="m2")]))
    assert names["Ash"]["matches"] == 1 and names["Ashley"]["matches"] == 1


def test_two_roster_rows_that_share_a_name_stay_apart():
    other = copy.deepcopy(REPORT)
    board = report_stats.pool([row(ids={"Ash": 41}), row(other, key="m2", ids={"Ash": 99})])
    assert sorted(p["matches"] for p in board["players"] if p["name"] == "Ash") == [1, 1]


def test_no_rating_of_any_kind_is_computed():
    board = report_stats.pool([row()])
    keys = {k.lower() for p in board["players"] for k in p}
    assert not {k for k in keys if "ktpr" in k or "rating" in k or "score" in k}
    assert "ktpr" not in " ".join(report_stats.SORTS).lower()


def test_no_steamid_or_roster_id_is_in_what_the_page_gets():
    board = report_stats.pool([row(ids={"Ash": 41})])
    text = json.dumps(board, default=str)
    assert "STEAM_" not in text and "player_id" not in text and "41" not in json.dumps(
        [p["name"] for p in board["players"]])


# ── columns the source does not support ──────────────────────────────────
def test_a_metric_the_reports_mark_unavailable_adds_nothing_and_is_named():
    r = copy.deepcopy(REPORT)
    for p in r["players"]:
        p["metric_status"]["damage_dealt"] = {"availability": "unavailable",
                                              "confidence": "unavailable", "reason_code": "not_supplied"}
    board = report_stats.pool([row(r)])
    assert "damage_dealt" in board["missing"]
    assert all(p["damage_dealt"] == 0 and p["damage_per_match"] is None for p in board["players"])


def test_a_metric_only_some_reports_carry_is_called_incomplete():
    r = copy.deepcopy(REPORT)
    for p in r["players"]:
        p["metric_status"]["damage_dealt"]["availability"] = "unavailable"
    board = report_stats.pool([row(), row(r, key="m2")])
    assert "damage_dealt" in board["partial"] and "damage_dealt" not in board["missing"]
    ash = by_name(board)["Ash"]
    assert ash["damage_dealt"] == 700 and ash["damage_per_match"] == pytest.approx(700)


@pytest.mark.parametrize("metric", ["assists", "cap_breaks"])
def test_a_pool_with_no_hud_fed_numbers_at_all_shows_no_column_for_them(metric):
    r = copy.deepcopy(REPORT)
    for p in r["players"]:
        p[metric] = 0                      # recorded as available, and nobody has one
    board = report_stats.pool([row(r)])
    assert metric in board["missing"]


def test_hud_fed_numbers_are_shown_once_any_player_has_one():
    assert any(p["assists"] for p in REPORT["players"])     # control: the fixture has assists
    assert "assists" not in report_stats.pool([row()])["missing"]


def test_an_empty_pool_is_empty_not_missing_everything():
    board = report_stats.pool([])
    assert board == {"players": [], "weapons": [], "matches": 0, "missing": [], "partial": []}


# ── weapons ──────────────────────────────────────────────────────────────
def test_the_weapons_board_totals_each_weapon_and_names_its_top_player():
    board = report_stats.pool([row(), row(key="m2")])
    garand = next(w for w in board["weapons"] if w["weapon"] == "garand")
    in_one = sum(w["kills"] for w in REPORT["weapons"] if w["weapon"] == "garand")
    assert garand["kills"] == 2 * in_one and garand["top_name"] == "Ash" and garand["top_kills"] == 12
    assert [w["kills"] for w in board["weapons"]] == sorted((w["kills"] for w in board["weapons"]), reverse=True)


# ── order ────────────────────────────────────────────────────────────────
def test_the_default_order_is_kills_and_an_unknown_sort_falls_back_to_it():
    players = report_stats.pool([row()])["players"]
    kills = [p["kills"] for p in report_stats.ordered(players, "kills")]
    assert kills == sorted(kills, reverse=True)
    assert report_stats.ordered(players, "drop table") == report_stats.ordered(players, "kills")


def test_a_player_with_no_value_sorts_last():
    players = [{"name": "a", "kd": None}, {"name": "b", "kd": 0.5}, {"name": "c", "kd": 2.0}]
    assert [p["name"] for p in report_stats.ordered(players, "kd")] == ["c", "b", "a"]


# ── which reports are pooled ─────────────────────────────────────────────
def test_the_query_takes_official_reports_of_one_edition_under_the_reports_own_rule(fake_db):
    seen = []
    fake_db.add("FROM lan_match_reports r", lambda p: seen.append(p) or [])
    report_stats.rows("philly-2027", staff=False, published=True)
    report_stats.rows("philly-2027", staff=True, published=False)
    import inspect
    src = inspect.getsource(report_stats.rows)
    assert "r.official=1" in src and "match_reports._visible(staff, published)" in src
    assert seen[0][0] == "philly-2027" and seen[1] == ("philly-2027",)


@pytest.mark.parametrize("raw,expect", [("philly-2026", "philly-2026"), ("PHILLY-2026", "philly-2026"),
                                        ("", None), ("x' OR 1=1", None), ("a" * 40, None)])
def test_only_an_edition_shaped_value_is_used_as_one(raw, expect):
    from app import config
    assert report_stats.edition_or_current(raw) == (expect or config.edition())


# ── the page ─────────────────────────────────────────────────────────────
@pytest.fixture
def site(fake_db):
    fake_db.flags = {}
    fake_db.admins = []
    fake_db.released = "2027-07-31 23:00:00"
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_settings WHERE k",
                lambda p: {"v": fake_db.flags[p[0]]} if p[0] in fake_db.flags else None)
    return fake_db


def arm(site):
    site.add("r.official=1 AND b.released_at IS NOT NULL",
             lambda p: [] if site.released is None else [row(released=site.released)])
    site.add("r.official=1 ORDER BY", lambda p: [row(released=site.released)])


def test_the_public_board_shows_the_pooled_numbers_once_published_and_released(client, site):
    from app import seeding
    arm(site)
    site.flags[seeding.flag_key("stats_published")] = "1"
    r = client.get("/stats")
    assert r.status_code == 200 and "Ash" in r.text and "Red Squad" in r.text
    assert "Staff preview" not in r.text and r.headers["cache-control"] == "private, no-store"
    assert "STEAM_" not in r.text and "KTPR is worked out after the event" in r.text


def test_unpublished_stats_read_no_report_table_for_the_public(client, site):
    """No rule for the report tables is registered, so a read past the gate
    would raise; the query for an unpublished edition can match no row."""
    seen = []
    site.add("FROM lan_match_reports r", lambda p: seen.append(p) or [])
    r = client.get("/stats")
    assert r.status_code == 200 and "Stats appear the night after" in r.text and "Ash" not in r.text
    from app import config
    assert seen == [(config.edition(), config.edition())]      # edition=%s ... AND r.edition <> %s


def test_an_unreleased_night_is_a_staff_preview_only(client, site):
    from app import seeding
    arm(site)
    site.flags[seeding.flag_key("stats_published")] = "1"
    site.released = None
    assert "Ash" not in client.get("/stats").text
    site.admins = [{"discord_id": DID}]
    sign_in(client, DID)
    page = client.get("/stats").text
    assert "Ash" in page and "Staff preview" in page


def test_a_failed_read_says_so_instead_of_erroring(client, site):
    def down(params):
        raise RuntimeError("no such column: official")
    site.add("FROM lan_match_reports r", down)
    r = client.get("/stats")
    assert r.status_code == 200 and "Stats are not available right now" in r.text


def test_the_page_hides_a_column_the_pool_does_not_carry_and_says_so(client, site):
    from app import seeding
    r = copy.deepcopy(REPORT)
    for p in r["players"]:
        p["assists"] = p["cap_breaks"] = 0
    site.add("r.official=1 AND b.released_at IS NOT NULL", [row(r)])
    site.flags[seeding.flag_key("stats_published")] = "1"
    page = client.get("/stats").text
    assert "sort=assists" not in page and "sort=cap_breaks" not in page
    assert "Not shown, because these reports do not carry it: assists, cap breaks." in page
    assert "sort=kills" in page                               # control: the table rendered


def test_the_event_nav_and_the_reports_index_link_the_board():
    tpl = Path(report_stats.__file__).parent / "templates"
    assert "('lan_stats', 'Stats', 'stats')" in (tpl / "_site_header.html").read_text(encoding="utf-8")
    assert "url_for('lan_stats')" in (tpl / "match_report_index.html").read_text(encoding="utf-8")


# ── what the batch stores for it ─────────────────────────────────────────
def report_writes(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_match_reports")]


def test_the_batch_marks_an_official_report_and_records_who_each_name_is(ktp_lan):  # noqa: F811
    batch.run_build(FakeStats(), DAY, EDITION, rerun=False, dry_run=False, generator=GEN)
    [params] = report_writes(ktp_lan)
    assert params[9] == 1
    ids = json.loads(params[10])
    assert set(ids) == {"Ash", "Birch", "Cedar", "Dogwood"} and len(set(ids.values())) == 4
    assert "player_ids" not in params[7] and "STEAM_" not in params[10]


def test_an_included_showmatch_is_stored_as_not_official_so_the_board_skips_it(ktp_lan):  # noqa: F811
    stats = FakeStats(rows={KEY: match_rows(), SHOW: match_rows()}, types={SHOW: 1})
    batch.run_build(stats, DAY, EDITION, rerun=False, dry_run=False, generator=GEN, include=[SHOW])
    assert {p[0]: p[9] for p in report_writes(ktp_lan)} == {KEY: 1, SHOW: 0}


def test_an_alias_two_teammates_share_is_recorded_for_neither(ktp_lan):  # noqa: F811
    rows_ = [{"id": 1, "steam_id": "STEAM_0:1:900001", "display_name": "Twin", "team": "Red Squad"},
             {"id": 2, "steam_id": "0:900002", "display_name": "Twin", "team": "Red Squad"},
             {"id": 3, "steam_id": "0:900003", "display_name": "Cedar", "team": "Blue Squad"}]
    ktp_lan.rules.insert(0, ("FROM lan_players p JOIN lan_teams t", rows_))
    assert batch.roster_ids(EDITION) == {("Blue Squad", "Cedar"): 3}
