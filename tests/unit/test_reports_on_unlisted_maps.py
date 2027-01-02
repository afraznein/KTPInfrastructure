"""A map the analytics tables have never seen must still get a report.

Every competitive map in the map list can be played the night it ships, before any
fit has halves on it. Each per-map table then has to answer with its stated default,
and the answer has to say so.
"""

from __future__ import annotations

import configparser
from pathlib import Path

import pytest

from scripts import excursions, flag_swing
from scripts.match_analytics import DEFAULT_SPAWN_OWNERSHIP, load_spawn_ownership

REPO = Path(__file__).resolve().parents[2]
NEW_MAPS = ("dod_catania_a8", "dod_chimelle_b1c", "dod_salerno_a505")


def listed_maps() -> list[str]:
    ini = configparser.ConfigParser(comment_prefixes=(";",), interpolation=None)
    ini.read_string((REPO / "config/local/ktp_maps.ini").read_text(encoding="utf-8"))
    return ini.sections()


def test_the_new_maps_are_listed():
    assert set(NEW_MAPS) <= set(listed_maps())


@pytest.mark.parametrize("map_name", [*listed_maps(), "dod_never_heard_of_it", "", None])
def test_every_listed_map_prices_and_names_its_source(map_name):
    cfg = flag_swing.FlagSwingConfig().for_map(map_name)
    cfg.validate()
    default = (flag_swing.FlagSwingConfig.flag_coefficient, flag_swing.FlagSwingConfig.alive_coefficient)
    if (cfg.flag_coefficient, cfg.alive_coefficient) == default:
        assert cfg.calibration == "uncalibrated_baseline"
    else:
        assert cfg.calibration != "uncalibrated_baseline"


@pytest.mark.parametrize("map_name", [*NEW_MAPS, "dod_never_heard_of_it", ""])
def test_a_map_with_no_entry_builds_its_blocks(map_name):
    owners = load_spawn_ownership(DEFAULT_SPAWN_OWNERSHIP, map_name)
    assert owners == {}
    states = [{"half": 1, "flag_index": i, "new_owner": 0, "game_time": 1.0} for i in range(5)]
    swing = flag_swing.build_flag_swing_shadow(
        states, [], [], [], [], None, map_name=map_name, source_available=True,
        temporal_valid=True, spawn_ownership=owners)
    assert swing["status"] and "timeline" in swing
    out = excursions.build_excursions([], [], [], states, map_name=map_name, source_available=True)
    assert out["status"]
