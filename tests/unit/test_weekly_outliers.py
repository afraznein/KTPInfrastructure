"""weekly_outliers.py: the z-score shrinkage and the alert exit, with no database.

The first live run (2026-10-05) ranked a 22-kill half at z=11.6 because the player's five
prior halves happened to sit within a point of each other. The fix blends the league's
spread into every player's own spread as PSEUDO pseudo-halves; these pin that behaviour
so a tidy baseline can never again out-rank a real three-sigma half.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "weekly_outliers.py"
spec = importlib.util.spec_from_file_location("weekly_outliers", SCRIPT)
wo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wo)


def half(pid, mid, h, **m):
    row = {"match_id": mid, "half": h, "map": "dod_anzio", "server": 1, "start": "2026-10-04",
           "player_id": pid, "player": f"p{pid}", "kills": 20, "deaths": 20, "headshots": 4,
           "damage": 3000, "shots": 300}
    for k in wo.CORE + wo.NET:
        row[k] = 1.0
    row.update(m)
    return row


def test_tight_own_baseline_is_shrunk_toward_the_league():
    # Player 1: five halves all exactly k100=10, then one at 12. Raw own sd = 0 -> z = inf/0.
    # The league (players 2-9) spreads k100 over 4..16, so the blended sd must be well
    # above zero and the half must land as a modest positive, not a headline.
    rows = [half(1, f"m{i}", 1, k100=10.0) for i in range(5)] + [half(1, "m9", 1, k100=12.0)]
    for p in range(2, 10):
        for i in range(5):
            rows.append(half(p, f"m{i}", 2, k100=4.0 + (p + i) % 13))
    wo.zscores(rows, min_prior=4)
    z = rows[5]["z_own_k100"]
    assert z is not None and 0.5 < z < 2.5, z


def test_real_three_sigma_half_still_flags():
    rows = [half(1, f"m{i}", 1, k100=10.0 + (i % 3)) for i in range(7)] + [half(1, "m9", 1, k100=25.0)]
    for p in range(2, 10):
        for i in range(5):
            rows.append(half(p, f"m{i}", 2, k100=8.0 + (p + i) % 5))
    wo.zscores(rows, min_prior=4)
    assert rows[7]["z_own_k100"] >= 3.0
    assert rows[7]["driver"] == "k100"
    assert rows[7]["score"] == abs(rows[7]["z_own_k100"])


def test_unscored_without_enough_prior_halves():
    rows = [half(1, f"m{i}", 1, k100=10.0) for i in range(3)]
    rows += [half(2, f"m{i}", 1, k100=10.0 + i) for i in range(6)]
    wo.zscores(rows, min_prior=4)
    assert all(r["score"] is None for r in rows[:3])
    assert all(r["score"] is not None for r in rows[3:])


def test_missing_metric_does_not_poison_the_score():
    rows = [half(1, f"m{i}", 1) for i in range(6)]
    rows[5]["reg"] = None  # no traced fires that half
    rows[5]["k100"] = 40.0
    for p in range(2, 8):
        for i in range(5):
            rows.append(half(p, f"m{i}", 2, k100=1.0 + i))
    wo.zscores(rows, min_prior=4)
    assert rows[5]["z_own_reg"] is None
    assert rows[5]["driver"] == "k100"


def test_chronic_ranks_the_always_bad_connection_not_the_one_off():
    rows = []
    # Player 1: worst-jitter client in 60% of windows every half (kroD- shape).
    rows += [half(1, f"m{i}", 1, jit_share=0.6, drop_share=0.0, lat_share=0.0, rewind_share=0.0) for i in range(6)]
    # Player 2: clean except one half at 60% -- a network event, not a connection.
    rows += [half(2, f"m{i}", 1, jit_share=0.6 if i == 0 else 0.02, drop_share=0.0, lat_share=0.0, rewind_share=0.0) for i in range(6)]
    for p in range(3, 15):
        rows += [half(p, f"m{i}", 2, jit_share=0.03, drop_share=0.02, lat_share=0.05, rewind_share=0.0) for i in range(6)]
    wo.zscores(rows, min_prior=4)
    chron = wo.chronic(rows, min_prior=4)
    assert [p["player_id"] for p in chron] == [1]
    assert chron[0]["net_driver"] == "jit_share"
    # ...while the one-off half is what the per-half own-z catches instead.
    assert rows[6]["z_own_jit_share"] > 2.0



def test_match_anomalies_flag_the_night_not_the_week():
    def m(mid, start, **k):
        d = {"match_id": mid, "match_type": 2, "map": "dod_halle", "start": start, "server": "s", "windows": 400,
             "drops_win": 3.0, "drops_max": 40.0, "maxunlag_win": 1.0, "loss_worst": 2.0, "jitter_worst": 90.0,
             "lagcomp_off": 0}
        d.update(k)
        return d
    ms = [m(f"old{i}", "2026-09-14", drops_win=2.0 + i % 4) for i in range(20)]
    ms += [m("quiet", "2026-10-04"), m("disaster", "2026-10-04", drops_win=320.0, maxunlag_win=290.0),
           m("lagcomp", "2026-10-04", lagcomp_off=3)]
    out = wo.match_anomalies(ms, cutoff="2026-10-01")
    assert [x["match_id"] for x in out] == ["disaster", "lagcomp"]
    assert out[0]["net_driver"] in ("drops_win", "maxunlag_win")
    assert all(x["match_id"] != "old0" for x in out)  # outside the window, even if extreme


def test_recent_change_flags_a_relapse_not_a_chronic_connection():
    rows = []
    # Player 1: chronic 60% jitter-worst all season -- no change.
    rows += [half(1, f"m{i}", 1, start="2026-09-20", jit_share=0.6) for i in range(6)]
    rows += [half(1, f"n{i}", 1, start="2026-10-05", jit_share=0.6) for i in range(3)]
    # Player 2: 5% all season, 60% in the last three halves -- a relapse.
    rows += [half(2, f"m{i}", 1, start="2026-09-20", jit_share=0.05 + 0.01 * (i % 2)) for i in range(6)]
    rows += [half(2, f"n{i}", 1, start="2026-10-05", jit_share=0.6) for i in range(3)]
    for p in range(3, 12):
        rows += [half(p, f"m{i}", 2, start="2026-09-20", jit_share=0.02 + 0.01 * (i % 3)) for i in range(5)]
    out = wo.recent_change(rows, cutoff="2026-10-01", min_recent=3, min_prior=4)
    assert [p["player_id"] for p in out] == [2]
    assert out[0]["change_driver"] == "jit_share"
    assert out[0]["z_jit_share"] > 2


def test_server_offsets_cancel_the_roster():
    rows = []
    # Players 1-9 each play two servers; server 7 adds 0.3 to everyone's jitter share, server 8 adds nothing.
    for p in range(1, 10):
        base = 0.05 * p
        rows += [half(p, f"a{i}", 1, server=8, jit_share=base) for i in range(3)]
        rows += [half(p, f"b{i}", 1, server=7, jit_share=base + 0.3) for i in range(3)]
    out = {s["server"]: s for s in wo.server_offsets(rows, min_halves=2, min_pairs=8)}
    assert abs(out[7]["jit_share"] - 0.15) < 1e-9 and abs(out[8]["jit_share"] + 0.15) < 1e-9
    assert out[7]["pairs"] == 9


def test_rank_servers_worst_player_first_and_gaps_last():
    pings = {(1, 10): 30.0, (2, 10): 90.0, (1, 11): 50.0, (2, 11): 55.0, (1, 12): 10.0}
    out = wo.rank_servers(pings, [1, 2])
    assert [r["server"] for r in out] == [11, 10, 12]  # 11: worst 55; 10: worst 90; 12: player 2 unmeasured
    assert out[2]["missing"] == [2]
    assert out[1]["worst_pid"] == 2 and out[1]["worst"] == 90.0


def test_engine_session_drop_rate_flags_a_loss_the_worst_of_share_hides():
    # Player 1 loses 1.3% of packets every match but a noisier neighbour is always drops-worst,
    # so their worst-of share is tiny; the engine counter is what catches them.
    rows = [half(1, f"m{i}", 1, drop_share=0.05, sess_drop_pct=1.3, sess_jitter=4.0) for i in range(6)]
    for p in range(2, 14):
        rows += [half(p, f"m{i}", 2, drop_share=0.06 + 0.01 * (i % 3), sess_drop_pct=0.02 + 0.005 * (i % 4), sess_jitter=4.0 + (p % 3)) for i in range(6)]
    wo.zscores(rows, min_prior=4)
    chron = wo.chronic(rows, min_prior=4)
    assert chron and chron[0]["player_id"] == 1 and chron[0]["net_driver"] == "sess_drop_pct"


def test_rows_without_a_session_are_scored_on_what_they_have():
    rows = [half(1, f"m{i}", 1, sess_jitter=None, sess_drop_pct=None, sess_lat_max=None, sess_loss_max=None) for i in range(6)]
    rows += [half(p, f"m{i}", 2) for p in range(2, 8) for i in range(5)]
    wo.zscores(rows, min_prior=4)
    assert rows[0]["z_own_sess_jitter"] is None and rows[0]["score"] is not None


def _zscores_reference(rows, min_prior):
    """The leave-one-out as first written: rebuild the others' list for every member."""
    import math
    import statistics
    from collections import defaultdict
    by_player, by_map = defaultdict(list), defaultdict(list)
    for r in rows:
        by_player[r["player_id"]].append(r)
        by_map[r["map"]].append(r)
    for metric in wo.CORE + wo.NET:
        league_vals = [r[metric] for r in rows if r[metric] is not None]
        league_sd = statistics.pstdev(league_vals) if len(league_vals) > 1 else 0.0
        for group, tag in ((by_player, "own"), (by_map, "map")):
            for members in group.values():
                for r in members:
                    others = [o[metric] for o in members if o is not r and o[metric] is not None]
                    v = r[metric]
                    r[f"z_{tag}_{metric}"] = None
                    r[f"n_{tag}_{metric}"] = len(others)
                    if v is None or len(others) < min_prior:
                        continue
                    mu, n, sd = statistics.fmean(others), len(others), statistics.pstdev(others)
                    if tag == "own":
                        sd = math.sqrt((n * sd * sd + wo.PSEUDO * league_sd * league_sd) / (n + wo.PSEUDO))
                    r[f"z_{tag}_{metric}"] = (v - mu) / sd if sd > 1e-9 else 0.0
                    r[f"mu_{tag}_{metric}"] = mu


def _random_rows(n, seed):
    import random
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        r = half(rnd.randrange(n // 12 + 1), f"m{i}", 1 + i % 2, map=f"dod_{rnd.randrange(5)}")
        for k in wo.CORE + wo.NET:
            # Large offsets with small spread are where a naive sum of squares cancels.
            r[k] = None if rnd.random() < 0.15 else 5000.0 + rnd.gauss(0, 0.5) if k == "ping_avg" else rnd.gauss(10, 3)
        rows.append(r)
    # A constant metric in one group, so the zero-spread branch is exercised.
    for r in rows:
        if r["player_id"] == 0:
            r["deaths"] = 7.0
    return rows


def test_linear_zscores_match_the_quadratic_original():
    import copy
    import pytest
    rows = _random_rows(1500, 7)
    ref = copy.deepcopy(rows)
    wo.zscores(rows, min_prior=4)
    _zscores_reference(ref, min_prior=4)
    checked = 0
    for a, b in zip(rows, ref):
        for k, v in b.items():
            if k.startswith(("z_", "n_", "mu_")):
                assert k in a, k
                if v is None:
                    assert a[k] is None, k
                else:
                    assert a[k] == pytest.approx(v, rel=1e-7, abs=1e-7), (k, a[k], v)
                    checked += 1
        assert set(k for k in a if k.startswith(("z_", "n_", "mu_"))) == \
               set(k for k in b if k.startswith(("z_", "n_", "mu_")))
    assert checked > 50000  # the comparison was not vacuous


def test_zscores_are_linear_in_the_season():
    # The quadratic version took minutes at this size and grew past the unit's 30-minute limit.
    import time
    rows = _random_rows(20000, 3)
    t = time.monotonic()
    wo.zscores(rows, min_prior=4)
    assert time.monotonic() - t < 30


class FakeDb:
    """Stands in for wo.q: answers the halves, settle and detail queries from fixed rows."""

    def __init__(self, halves, detail, settle="2026-12-04 06:00:00"):
        self.halves, self.detail, self.settle = halves, detail, settle
        self.detail_batches = []

    def __call__(self, sql, db, label=None):
        if "FROM ktp_match_stats s" in sql:
            return [list(r) for r in self.halves]
        if sql.startswith("SELECT DATE_SUB(NOW()"):
            return [[self.settle]]
        if "ktp_ac_weapon_fires" in sql:
            asked = [m for m in {r[1] for r in self.detail} | {h[0] for h in self.halves} if f"'{m}'" in sql]
            self.detail_batches.append(sorted(asked))
            return [list(r) for r in self.detail if r[1] in asked]
        if "ktp_net_intervals" in sql:
            return []
        raise AssertionError(sql[:80])


def _h(mid, h, pid, steam, end):
    return (mid, str(h), "0", "dod_anzio", "3", "2026-11-29 20:00:00", end, str(pid), f"n{pid}", f"n{pid}",
            "10", "8", "3", "1200", steam, "NULL", "NULL", "NULL", "NULL")


HALVES = [_h("old", 1, 1, "1:111", "2026-11-29 20:30:00"), _h("old", 2, 1, "1:111", "2026-11-29 21:00:00"),
          _h("new", 1, 1, "1:111", "2026-12-06 20:30:00")]
DETAIL = [("f", "old", "1", "steam_0:1:111", "200", "100", "60"), ("p", "old", "1", "1", "45.5", "3.2", "NULL"),
          ("f", "old", "2", "STEAM_0:1:111", "100", "40", "20"),
          ("f", "new", "1", "STEAM_0:1:111", "300", "150", "90"), ("p", "new", "1", "1", "50.0", "1.0", "NULL")]


def test_detail_attaches_to_its_half_and_player(monkeypatch):
    fake = FakeDb(HALVES, DETAIL)
    monkeypatch.setattr(wo, "q", fake)
    rows = {(r["match_id"], r["half"]): r for r in wo.load("hlstatsx", "2026-09-13")}
    # Steam ids compare case-insensitively, as the collated SQL join did.
    assert rows[("old", 1)]["shots"] == 200 and rows[("old", 1)]["on_target"] == 0.5 and rows[("old", 1)]["reg"] == 0.6
    assert rows[("old", 1)]["ping_avg"] == 45.5
    assert rows[("old", 2)]["shots"] == 100 and rows[("old", 2)]["ping_avg"] is None
    assert rows[("new", 1)]["k100"] == 100 * 10 / 300


def test_cache_keeps_settled_matches_and_rereads_the_rest(monkeypatch, tmp_path):
    cache = tmp_path / "detail-cache.tsv"
    first = FakeDb(HALVES, DETAIL)
    monkeypatch.setattr(wo, "q", first)
    before = wo.load("hlstatsx", "2026-09-13", cache_path=str(cache))
    assert first.detail_batches == [["new", "old"]]
    cached = wo.load_cache(str(cache))
    assert set(cached) == {"old"}  # "new" ended after the settle cutoff
    assert len(cached["old"]) == 3

    second = FakeDb(HALVES, DETAIL)
    monkeypatch.setattr(wo, "q", second)
    after = wo.load("hlstatsx", "2026-09-13", cache_path=str(cache))
    assert second.detail_batches == [["new"]]
    key = lambda rs: sorted((r["match_id"], r["half"], r["shots"], r["ping_avg"]) for r in rs)
    assert key(after) == key(before)


def test_a_cache_from_another_version_is_ignored(monkeypatch, tmp_path):
    cache = tmp_path / "detail-cache.tsv"
    cache.write_text("# weekly_outliers detail cache v0\nm\told\n", encoding="utf-8", newline="\n")
    fake = FakeDb(HALVES, DETAIL)
    monkeypatch.setattr(wo, "q", fake)
    wo.load("hlstatsx", "2026-09-13", cache_path=str(cache))
    assert fake.detail_batches == [["new", "old"]]
    assert cache.read_text(encoding="utf-8").startswith(wo.CACHE_HEADER + "\n")


def test_detail_is_read_in_batches_and_each_batch_is_kept(monkeypatch, tmp_path):
    halves = [_h(f"m{i:02d}", 1, 1, "1:111", "2026-11-01 21:00:00") for i in range(5)]
    detail = [("f", f"m{i:02d}", "1", "STEAM_0:1:111", "10", "5", "1") for i in range(5)]
    fake = FakeDb(halves, detail)
    calls = []

    def dies_on_third(sql, db, label=None):
        if "ktp_ac_weapon_fires" in sql:
            calls.append(1)
            if len(calls) == 3:
                raise SystemExit("mysql failed (killed)")
        return fake(sql, db, label)

    monkeypatch.setattr(wo, "q", dies_on_third)
    cache = tmp_path / "c.tsv"
    try:
        wo.load_detail("hlstatsx", "2026-09-13", wo.TYPES, {f"m{i:02d}": True for i in range(5)}, str(cache), batch=2)
    except SystemExit:
        pass
    assert fake.detail_batches == [["m00", "m01"], ["m02", "m03"]]
    assert set(wo.load_cache(str(cache))) == {"m00", "m01", "m02", "m03"}


def test_detail_sql_quotes_match_ids():
    sql = wo.detail_sql(["a'b", "c\\d"], "2026-09-13")
    assert "'a''b'" in sql and "'c\\\\d'" in sql


def _website(match, members, steam):
    alias = {1: "ace", 2: "bee", 3: "cee"}
    tables = {"match": match, "season_team_member": [{"player_id": p} for p in members],
              "player": [{"id": p, "alias": alias[p]} for p in members],
              "player_steam": [{"player_id": p, "steam_id64": s} for p, s in steam.items()]}
    return lambda table, query: tables[table]


def test_fixture_players_maps_steam64_to_the_hlstats_id_and_names_the_unlinked():
    read = _website([{"home_season_team_id": 7, "away_season_team_id": 8}], [1, 2, 3],
                    {1: str(wo.STEAM64_BASE + 2 * 4242 + 1), 2: wo.STEAM64_BASE + 2 * 77})
    linked, unlinked = wo.fixture_players(1040, read)
    assert linked == {"1:4242": "ace", "0:77": "bee"}
    assert unlinked == ["cee"]


@pytest.mark.parametrize("match", [[], [{"home_season_team_id": 7, "away_season_team_id": None}]])
def test_fixture_players_refuses_a_fixture_it_cannot_roster(match):
    with pytest.raises(SystemExit):
        wo.fixture_players(1040, _website(match, [1], {}))


def test_pick_fixture_ranks_the_rostered_and_names_who_it_left_out(monkeypatch, capsys):
    monkeypatch.setattr(wo, "fixture_players", lambda mid: ({"1:4242": "ace", "0:77": "bee"}, ["cee"]))

    def q(sql, db, label=None):
        if "hlstats_PlayerUniqueIds" in sql:
            return [["501", "1:4242"]]  # bee has a Steam link and no history
        return [["501", "10", "NY1", "40.0", "9"]]
    monkeypatch.setattr(wo, "q", q)
    assert wo.pick_fixture("hlstatsx", "2026-09-13", 1040) == 0
    out = capsys.readouterr()
    assert "NY1" in out.out and "ace" in out.out
    assert "left out: cee" in out.err and "left out: bee" in out.err


def _with_roster_stub():
    # 1797213436-CHI1: a substitute's row for the half he did not play is all zeros with no
    # fires, and deaths=0 against a ~23-death baseline ranked it at z=-5.1.
    rows = [half(1, f"m{i}", 1, deaths=18.0 + i % 6) for i in range(10)]
    stub = half(1, "m10", 2, kills=0, deaths=0, headshots=0, damage=0, shots=None)
    for k in wo.CORE:
        stub[k] = None
    stub["deaths"] = 0
    rows.append(stub)
    for p in range(2, 8):
        rows += [half(p, f"m{i}", 1, deaths=15.0 + (p + i) % 9) for i in range(6)]
    return rows, stub


def test_a_half_with_no_activity_is_not_scored_or_used_as_a_baseline():
    rows, stub = _with_roster_stub()
    wo.zscores(rows, min_prior=4)
    assert stub["score"] is None and stub["z_own_deaths"] is None and stub["no_data"]
    assert all(r["n_own_deaths"] == 9 for r in rows[:10])   # the stub is not one of the others
    assert not any(r["no_data"] for r in rows if r is not stub)


def test_zero_kills_and_deaths_with_shots_is_still_a_played_half():
    rows, stub = _with_roster_stub()
    stub["shots"] = 40.0
    wo.zscores(rows, min_prior=4)
    assert not stub["no_data"] and stub["score"] is not None


def test_report_lists_no_data_halves_apart_and_they_cannot_alert():
    rows, stub = _with_roster_stub()
    for r in rows:
        r.update(type="official", match_name=r["player"], jit_share=0.0, ping_sd=None)
    wo.zscores(rows, min_prior=4)
    text = wo.report(rows, [stub], top=15, alert_z=3.0, min_prior=4)
    assert "1 player-halves with no data" in text and "p1 m10 h2" in text
    assert "unscored: fewer than" not in text
    assert max((r["score"] for r in [stub] if r["score"] is not None), default=0.0) < 3.0


def _null_half(mid, h, pid, steam, end, stats=("NULL", "NULL", "NULL", "NULL")):
    r = list(_h(mid, h, pid, steam, end))
    r[10:14] = stats
    return tuple(r)


def test_a_half_whose_stats_are_null_loads_and_is_not_scored(monkeypatch):
    # 1.3-7538-NY3 h1: every player's kills/deaths/headshots/damage NULL, and int('NULL')
    # killed the whole run before any report was written.
    halves = HALVES + [_null_half("ny3", 1, 1, "1:111", "2026-12-18 16:00:00"),
                       _null_half("ny3", 2, 1, "1:111", "2026-12-18 16:30:00", ("4", "NULL", "1", "500"))]
    monkeypatch.setattr(wo, "q", FakeDb(halves, DETAIL + [("f", "ny3", "1", "STEAM_0:1:111", "50", "20", "10")]))
    rows = wo.load("hlstatsx", "2026-09-13")
    by = {(r["match_id"], r["half"]): r for r in rows}
    assert by[("ny3", 1)]["stats_missing"] and by[("ny3", 1)]["kills"] == 0
    assert by[("ny3", 2)]["stats_missing"]   # one NULL count is as unknowable as four
    assert not by[("old", 1)]["stats_missing"]
    wo.zscores(rows, min_prior=1)
    assert by[("ny3", 1)]["no_data"] and by[("ny3", 1)]["score"] is None  # shots alone do not rescue it
    assert by[("ny3", 2)]["no_data"] and not by[("old", 1)]["no_data"]


def test_count_reads_mysql_null_as_missing():
    assert wo.count("NULL") == 0 and wo.count("") == 0 and wo.count("7") == 7
    with pytest.raises(ValueError):
        wo.count("seven")


@pytest.mark.parametrize("boom", [ValueError("invalid literal for int(): 'NULL'"),
                                  SystemExit("mysql failed (1): gone away")])
def test_a_crash_exits_3_not_the_alert_exit(monkeypatch, capsys, boom):
    def main():
        raise boom
    monkeypatch.setattr(wo, "main", main)
    assert wo.run() == wo.CRASH == 3
    assert "FAILED (exit 3)" in capsys.readouterr().err


@pytest.mark.parametrize("rc", [0, 1, 2])
def test_designed_exits_pass_through(monkeypatch, rc):
    monkeypatch.setattr(wo, "main", lambda: rc)
    assert wo.run() == rc


def test_argparse_usage_exit_is_not_rewritten(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["weekly_outliers.py", "--no-such-flag"])
    with pytest.raises(SystemExit) as e:
        wo.run()
    assert e.value.code == 2


UNIT = SCRIPT.parent / "systemd" / "ktp-weekly-outliers.service"


def _exec_script(tmp_path, stub_body):
    """The unit's ExecStart shell body, pointed at a temp dir and a stub for the script."""
    line = next(l for l in UNIT.read_text(encoding="utf-8").splitlines() if l.startswith("ExecStart="))
    body = re.search(r"/bin/sh -c '(.*)'$", line).group(1).replace("%%", "%")
    assert body.count("/var/lib/ktp-weekly-outliers") == 1 and body.count("/usr/local/bin/weekly_outliers.py") == 1
    stub = tmp_path / "stub.sh"
    stub.write_bytes(("#!/bin/sh\n" + stub_body + "\n").encode())
    stub.chmod(0o755)
    return body.replace("/var/lib/ktp-weekly-outliers", str(tmp_path)).replace("/usr/local/bin/weekly_outliers.py", str(stub))


needs_posix = pytest.mark.skipif(os.name != "posix" or not shutil.which("stat"), reason="runs the unit's /bin/sh body")


@needs_posix
@pytest.mark.parametrize("rc,writes,dated", [
    (1, True, True), (0, True, True),
    (1, False, False),   # a traceback the script never caught: exit 1, latest.md is last week's
    (3, False, False), (2, False, False), (3, True, False),
])
def test_unit_dates_latest_md_only_when_this_run_wrote_it(tmp_path, rc, writes, dated):
    stale = tmp_path / "latest.md"
    stale.write_text("last week\n")
    old = 1_700_000_000
    os.utime(stale, (old, old))
    stub = (f'echo this week > "{stale}"\n' if writes else "") + f"exit {rc}"
    p = subprocess.run(["/bin/sh", "-c", _exec_script(tmp_path, stub)], capture_output=True, text=True)
    assert p.returncode == rc
    weeks = list(tmp_path.glob("week-*.md"))
    assert bool(weeks) == dated, (weeks, p.stderr)
    if dated:
        assert weeks[0].read_text() == "this week\n"
    elif rc in (0, 1):
        assert "predates this run" in p.stderr
