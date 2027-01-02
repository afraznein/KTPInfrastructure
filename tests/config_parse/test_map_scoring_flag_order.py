"""Per-flag tick values must land on the flag the config's digit pays.

Digit N of `mp_clan_scoring_values_*` pays the Nth control point in the map file.
Reading the string as HUD order, or as its reverse, produces a plausible vector on
the wrong flags, and no reader downstream can tell.
"""

from __future__ import annotations

import json

import pytest

from scripts import map_scoring_facts as facts

from .conftest import CONFIG_ROOT

ANALYTICS = CONFIG_ROOT / "analytics"

# A re-cut whose file order differs from the map its config was written for, so the
# config pays the wrong flags in game too. The values here say what the config does.
CONFIG_WRITTEN_FOR_ANOTHER_ORDER = {"dod_anzio3_b1"}


def _by_name() -> dict[str, dict]:
    entries = json.loads((ANALYTICS / "map_scoring.json").read_text(encoding="utf-8"))["maps_by_name"]
    return {e["map_name"]: e for e in entries if e["map_config"]}


@pytest.mark.parametrize("map_name, allies, axis", [
    # Flag values as the map author states them in each config's own header.
    ("dod_catania_a8", [0, 2, 1, 2, 1], [1, 2, 1, 2, 0]),
    ("dod_chimelle_b1c", [0, 1, 1, 2], [2, 1, 1, 0]),
    ("dod_salerno_a505", [0, 0, 2, 1, 1], [1, 1, 2, 0, 0]),
])
def test_new_maps_pay_the_flags_their_configs_describe(map_name, allies, axis):
    entry = _by_name()[map_name]
    assert (entry["tick_value_allies"], entry["tick_value_axis"]) == (allies, axis)


def test_a_sides_own_first_flag_never_pays_it_more_than_any_other():
    wrong = {
        name
        for name, e in _by_name().items()
        if e["tick_value_allies"][0] != min(e["tick_value_allies"])
        or e["tick_value_axis"][-1] != min(e["tick_value_axis"])
    }
    # Equality both ways: a fixed map must leave the exception list.
    assert wrong == CONFIG_WRITTEN_FOR_ANOTHER_ORDER


def _merge(tmp_path, entry):
    flags = tmp_path / "flags.json"
    flags.write_text(json.dumps({"maps": {"dod_x": entry}}), encoding="utf-8")
    scored = {"maps": [{"map_config": "x", "flags": 3, "config_digits_allies": "012",
                        "config_digits_axis": "210", "scoring_delay_seconds": 30,
                        "capout_bonus_allies": 40, "capout_bonus_axis": 40}]}
    return facts.merge_flag_facts(scored, flags)["maps_by_name"][0]


def test_digits_follow_the_map_files_order(tmp_path):
    got = _merge(tmp_path, {"config": "x", "flags": [], "scoring_digit_order": [0, 2, 1]})
    assert got["tick_value_allies"] == [0, 2, 1]
    assert got["tick_value_axis"] == [2, 0, 1]


def test_a_map_with_no_known_order_has_no_tick_values(tmp_path):
    got = _merge(tmp_path, {"config": "x", "flags": []})
    assert got["tick_value_allies"] is None and got["tick_value_axis"] is None
    assert got["scoring_delay_seconds"] == 30


def test_an_order_that_does_not_cover_the_digits_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="does not cover"):
        _merge(tmp_path, {"config": "x", "flags": [], "scoring_digit_order": [0, 1]})
