"""The model entrant's pick rules (scripts/mmr/model_entrant.py), on made-up series.

The entry must be one the website's `ktp.prediction_submit` would accept: the
favourite wins exactly the maps that take the series, and a match the site
would refuse gets no entry.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytest.importorskip("openskill")   # ladder.py imports it at module level
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "mmr"))
import ladder as L  # noqa: E402
import model_entrant as ME  # noqa: E402

NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)
SERIES = dict(id=7, home_season_team_id=1, away_season_team_id=2, status="scheduled",
              scheduled_at="2027-01-11T01:00:00+00:00", bracket_round=1, series_length=None)
STRONG, WEAK = ["a", "b", "c", "d"], ["w", "x", "y", "z"]


def test_entry_is_a_sweep_for_the_favourite():
    assert ME.entry(SERIES, 0.31)["maps"] == [
        dict(map_number=1, winner_season_team_id=2), dict(map_number=2, winner_season_team_id=2)]
    assert [r["map_number"] for r in ME.entry(dict(SERIES, series_length=5), 0.8)["maps"]] == [1, 2, 3]
    assert len(ME.entry(dict(SERIES, series_length=1), 0.8)["maps"]) == 1


def test_exact_tie_goes_to_the_home_side_and_says_so():
    e = ME.entry(SERIES, 0.5)
    assert e["tie"] and e["pick_season_team_id"] == 1
    assert not ME.entry(SERIES, 0.51)["tie"]


@pytest.mark.parametrize("change", [
    dict(bracket_round=None), dict(status="completed"), dict(scheduled_at=None),
    dict(scheduled_at="2027-01-09T01:00:00+00:00"), dict(away_season_team_id=None)])
def test_a_match_the_site_refuses_gets_no_entry(change):
    assert ME.takes_predictions(SERIES, "playoffs", NOW)
    assert not ME.takes_predictions(dict(SERIES, **change), "playoffs", NOW)


def test_season_must_be_live_or_playoffs():
    assert ME.takes_predictions(SERIES, "live", NOW)
    assert not ME.takes_predictions(SERIES, "completed", NOW)
    assert not ME.takes_predictions(SERIES, None, NOW)


def test_thin_roster_gets_no_forecast():
    assert ME.forecast(L.prediction_model(), SERIES, {1: set(STRONG), 2: {"w", "x", "y"}}) is None


def test_walk_forward_forecasts_before_it_applies_the_result():
    """The series' own result must not be in its own entry."""
    reg = dict(match_id="league-1", when="2027-01-01", t1=STRONG, t2=WEAK, y=1.0,
               home_team="S", away_team="W", shares=None)
    upset = dict(reg, match_id="league-7", when="2027-01-11", y=0.0)   # the weak side wins the series
    fixtures = {1: dict(SERIES, id=1, bracket_round=None), 7: SERIES}
    rows = ME.walk_forward([reg, upset], fixtures, {1: set(STRONG), 2: set(WEAK)}, L.prediction_model())
    assert len(rows) == 1                               # the regular-season fixture is not a series
    assert rows[0]["pick_season_team_id"] == 1          # called from the earlier result only
    assert rows[0]["right"] is False and rows[0]["p_home"] > 0.5
