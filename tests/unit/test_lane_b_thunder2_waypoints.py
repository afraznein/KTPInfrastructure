"""The dod_thunder2 waypoint graph reaches door 241 from every allied spawn and crosses it.

Structural checks always run. The map checks need the pinned BSP (sha256 0c9d4ae5..., the
build `build/lane-b/Dockerfile` bakes from FastDL) and skip without it: point
KTP_THUNDER2_BSP at a copy.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

import pytest

from scripts import lane_b_waypoints as wp
from tests.e2e_stats import door_hold_scenario

ROOT = Path(__file__).resolve().parents[2]
DRIVE = ROOT / "tests/e2e_stats/diagnostics/KTPAssistDrive.sma"


def _graph() -> dict:
    return json.loads(wp.GRAPH.read_text(encoding="utf-8"))


def _index(graph: dict, flag: str) -> int:
    return next(i for i, n in enumerate(graph["nodes"]) if flag in n["flags"])


def _find(graph: dict, origin) -> int:
    return next(i for i, n in enumerate(graph["nodes"]) if tuple(n["origin"]) == tuple(origin))


def _drive_vec(name: str) -> tuple[float, ...]:
    m = re.search(rf"{name}\[3\] = \{{ ([^}}]*) \}}", DRIVE.read_text(encoding="utf-8"))
    assert m, name
    return tuple(float(v) for v in m.group(1).split(","))


def test_committed_graph_is_structurally_sound():
    assert wp.structural_problems(_graph()) == []


def test_graph_targets_the_scenarios_map_and_door():
    graph = _graph()
    assert graph["map_md5"] == door_hold_scenario.MAP_MD5
    assert graph["map"] == door_hold_scenario.MAP
    assert tuple(graph["hinge"]) == _drive_vec("DD_HINGE")


def test_door_crossing_uses_the_drives_own_positions():
    graph = _graph()
    assert wp.SOUTH == _drive_vec("DD_VICTIM") == door_hold_scenario._PLACED_AT
    assert wp.OPENER == _drive_vec("DD_OPENER")
    assert wp.PARK == _drive_vec("DD_PARK")
    door = _index(graph, "door")
    adj = {n for e in graph["edges"] if door in e for n in e if n != door}
    assert {_find(graph, wp.SOUTH), _find(graph, wp.OPENER)} <= adj


def test_door_side_classifies_the_sweep():
    assert wp.door_side(wp.SOUTH) == "south"
    assert wp.door_side(wp.OPENER) == "north"
    assert wp.door_side(wp.PARK) == ""
    # Behind the hinge, the leaf never reaches.
    assert wp.door_side((wp.HINGE[0] - 20, wp.HINGE[1] - 20, -76.0)) == ""


def test_a_shortcut_around_the_door_is_caught():
    graph = _graph()
    graph["edges"].append([_find(graph, wp.SOUTH), _find(graph, wp.PARK)])
    assert any("without crossing the doorway" in p for p in wp.structural_problems(graph))


def test_a_door_joined_on_one_side_only_is_caught():
    graph = _graph()
    door, opener = _index(graph, "door"), _find(graph, wp.OPENER)
    graph["edges"] = [e for e in graph["edges"] if sorted(e) != sorted([door, opener])]
    problems = wp.structural_problems(graph)
    assert any("both sides" in p for p in problems)


def test_a_detached_node_and_a_long_edge_are_caught():
    graph = _graph()
    graph["nodes"].append({"origin": [0.0, 0.0, 0.0], "flags": []})
    assert any("not connected" in p for p in wp.structural_problems(graph))
    graph = _graph()
    graph["edges"].append([0, _index(graph, "goal")])
    assert any("over" in p for p in wp.structural_problems(graph))


def test_a_graph_for_another_map_build_is_caught():
    graph = _graph()
    graph["map_md5"] = "0" * 32
    assert any("not dod_thunder2" in p for p in wp.structural_problems(graph))


def _bsp_path() -> Path:
    path = os.environ.get("KTP_THUNDER2_BSP")
    if not path or not Path(path).is_file():
        pytest.skip("set KTP_THUNDER2_BSP to the pinned dod_thunder2.bsp for the map checks")
    if wp.bsp_md5(Path(path)) != wp.MAP_MD5:
        pytest.fail(f"{path} is not the {wp.MAP_MD5} build")
    return Path(path)


@pytest.fixture(scope="module")
def bsp():
    return wp.Bsp(_bsp_path())


def test_every_node_stands_every_edge_walks_every_spawn_connects(bsp):
    assert wp.map_problems(_graph(), bsp) == []


def test_door_241_is_the_door_at_the_hinge(bsp):
    ent = bsp.ents[wp.DOOR_ENTITY]
    assert ent["classname"] == "func_door_rotating"
    assert tuple(float(v) for v in ent["origin"].split()) == wp.HINGE


def test_the_closed_leaf_blocks_the_doorway_and_the_open_one_does_not(bsp):
    assert wp.Walker(bsp).solid(wp.DOORWAY)
    assert not wp.walker(bsp).solid(wp.DOORWAY)


def test_a_node_in_a_wall_is_caught(bsp):
    graph = _graph()
    # Straight through the doorway's west jamb.
    graph["nodes"][_index(graph, "door")]["origin"] = [-160.0, -920.0, -76.0]
    assert any("not a standing origin" in p for p in wp.map_problems(graph, bsp))


def test_an_edge_through_a_wall_is_caught(bsp):
    graph = copy.deepcopy(_graph())
    # South spot to opener runs through the leaf's line beside the doorway column.
    graph["edges"].append([_find(graph, wp.SOUTH), _find(graph, wp.OPENER)])
    assert any("not walkable" in p for p in wp.map_problems(graph, bsp))


def test_a_spawn_with_no_node_in_reach_is_caught(bsp):
    graph = _graph()
    keep = [_find(graph, p) for p in (wp.SOUTH, wp.DOORWAY, wp.OPENER, wp.PARK)]
    renumber = {old: new for new, old in enumerate(keep)}
    graph["nodes"] = [graph["nodes"][i] for i in keep]
    graph["edges"] = [[renumber[a], renumber[b]] for a, b in graph["edges"]
                      if a in renumber and b in renumber]
    problems = wp.map_problems(graph, bsp)
    assert sum("reaches no node" in p for p in problems) == len(wp.allied_spawns(bsp))


def test_a_drop_off_a_ledge_is_not_a_walk(bsp):
    w = wp.walker(bsp)
    # Off the raised walkway by the allied spawn, 48 units down to the floor beside it.
    top, floor = (1168.0, -2608.0, -44.0), (1236.0, -2540.0, -92.0)
    assert w.standing(top) and w.standing(floor)
    assert not w.walkable(top, floor)
    assert not w.walkable(floor, top)
