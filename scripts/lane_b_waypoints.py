"""Generate and check the bot waypoint graph the Lane B door scenario needs on dod_thunder2.

The graph runs from every allied spawn to rotating door 241 (hinge -152 -920 -66), through
the doorway and out on the north side, so a bot that spawns there has a route that crosses
the door's swept area. It is stored format-neutral, as JSON next to the image build, and is
derived from the map's own clip hulls rather than placed by hand. `encode` turns it into the
new_bot `.wpt` the Lane B image installs.

    python scripts/lane_b_waypoints.py generate --bsp dod_thunder2.bsp
    python scripts/lane_b_waypoints.py encode
    python scripts/lane_b_waypoints.py validate --bsp dod_thunder2.bsp

`validate` without --bsp runs only the structural checks, plus the check that the committed
`.wpt` is exactly what `encode` produces.
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bsp_walk import Bsp, Walker  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / "build/lane-b/waypoints/dod_thunder2.json"
WPT = ROOT / "build/lane-b/waypoints/dod_thunder2.wpt"

MAP = "dod_thunder2"
MAP_MD5 = "68d6c078e63d7c32e75cc3de1ca5793f"
DOOR_ENTITY = 241
HINGE = (-152.0, -920.0, -66.0)
# The leaf's reach from the hinge plus the player's half-width: inside this, the leaf can touch him.
SWEEP_RADIUS = 56.0 + 16.0
GRID = 16.0
MAX_EDGE = 192.0
EXPAND_LIMIT = 200_000

# The door crossing, south to north. The south spot and the opener are the drive's own
# positions (KTPAssistDrive.sma DD_VICTIM / DD_OPENER); the doorway is the only clear column
# through the closed leaf's line; the park spot is clear of the leaf's full swing.
SOUTH = (-111.0, -964.0, -76.0)
DOORWAY = (-128.0, -920.0, -76.0)
OPENER = (-124.0, -880.0, -76.0)
PARK = (-124.0, -820.0, -76.0)
# The spawn block's north rows are out of MAX_EDGE of the corridor; one node joins them.
SPAWN_HUB = (1376.0, -2192.0, -92.0)


def bsp_md5(path: Path) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def allied_spawns(bsp: Bsp) -> list[tuple[float, float, float]]:
    return [tuple(float(v) for v in e["origin"].split())
            for e in bsp.ents if e.get("classname") == "info_player_allies"]


def walker(bsp: Bsp) -> Walker:
    # The bot opens door 241 by walking into it, so its leaf never blocks the route.
    return Walker(bsp, ignore=frozenset({DOOR_ENTITY}))


def _astar(w: Walker, start, goal) -> list[tuple[float, float, float]]:
    def key(p):
        return (round(p[0] / GRID), round(p[1] / GRID), int(p[2]))

    heap = [(math.dist(start, goal), 0.0, start)]
    came, cost, at = {key(start): None}, {key(start): 0.0}, {key(start): start}
    expanded = 0
    while heap:
        _, g, p = heapq.heappop(heap)
        if math.dist(p, goal) < GRID * 1.5 and w.walkable(p, goal):
            path, k = [goal, p], key(p)
            while came[k] is not None:
                k = came[k]
                path.append(at[k])
            return path[::-1]
        expanded += 1
        if expanded > EXPAND_LIMIT:
            break
        ix, iy = round(p[0] / GRID), round(p[1] / GRID)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if not (dx or dy):
                    continue
                x, y = (ix + dx) * GRID, (iy + dy) * GRID
                z = w.ground(x, y, p[2])
                if z is None:
                    continue
                q = (x, y, z)
                ng = g + math.dist(p, q)
                if ng >= cost.get(key(q), math.inf) or not w.walkable(p, q):
                    continue
                cost[key(q)], came[key(q)], at[key(q)] = ng, key(p), q
                heapq.heappush(heap, (ng + math.dist(q, goal), ng, q))
    raise RuntimeError(f"no walkable route from {start} to {goal}")


def _thin(w: Walker, path):
    out, i = [path[0]], 0
    while i < len(path) - 1:
        j = next(k for k in range(len(path) - 1, i, -1)
                 if k == i + 1 or (math.dist(path[i], path[k]) <= MAX_EDGE
                                   and w.walkable(path[i], path[k])))
        out.append(path[j])
        i = j
    return out


def generate(bsp: Bsp) -> dict:
    w = walker(bsp)
    spawns = allied_spawns(bsp)
    hub = (SPAWN_HUB[0], SPAWN_HUB[1], w.ground(SPAWN_HUB[0], SPAWN_HUB[1], SPAWN_HUB[2]))
    first = min(spawns, key=lambda s: math.dist(s, SOUTH))
    start = (round(first[0] / GRID) * GRID, round(first[1] / GRID) * GRID)
    start = (*start, w.ground(start[0], start[1], first[2]))
    corridor = _thin(w, _astar(w, start, SOUTH))
    points = [hub] + corridor + [DOORWAY, OPENER, PARK]
    nodes = [{"origin": [float(c) for c in p], "flags": []} for p in points]
    index = {tuple(n["origin"]): i for i, n in enumerate(nodes)}
    nodes[index[DOORWAY]]["flags"].append("door")
    nodes[index[SOUTH]]["flags"].append("door_sweep")
    nodes[index[OPENER]]["flags"].append("door_sweep")
    nodes[index[PARK]]["flags"].append("goal")

    edges = set()
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = tuple(nodes[i]["origin"]), tuple(nodes[j]["origin"])
            if math.dist(a, b) <= MAX_EDGE and w.walkable(a, b) and w.walkable(b, a):
                edges.add((i, j))
    return {
        "map": MAP,
        "map_md5": MAP_MD5,
        "door_entity": DOOR_ENTITY,
        "hinge": list(HINGE),
        "nodes": nodes,
        "edges": sorted([list(e) for e in edges]),
    }


def _adjacency(graph: dict) -> dict[int, set[int]]:
    adj = {i: set() for i in range(len(graph["nodes"]))}
    for a, b in graph["edges"]:
        adj[a].add(b)
        adj[b].add(a)
    return adj


def _reachable(adj, start: int) -> set[int]:
    seen, stack = {start}, [start]
    while stack:
        for n in adj[stack.pop()] - seen:
            seen.add(n)
            stack.append(n)
    return seen


# new_bot 0.2.2's waypoint file, reversed from its stock files: every stock file decodes
# and re-encodes byte-identically (tests/unit/test_lane_b_wpt.py).
WPT_MAGIC = b"new_bot\0"
WPT_VERSION = 3
WPT_ALLIES = 1 << 0
WPT_AXIS = 1 << 1
WPT_DELETED = 1 << 31
WPT_NO_CONNECT = -1
WPT_CREATOR = "KTP Lane B, generated from dod_thunder2.json"
# Version 3 appends one priority byte per flag index; 1 is the bot's own default.
FLAG_PRIORITY_SLOTS = 24
DEFAULT_FLAG_PRIORITY = 1
_WPT_HEADER = struct.Struct("<8siii32s64s")
_WPT_NODE = struct.Struct("<IhH3f3f")


@dataclass
class WptNode:
    origin: tuple[float, float, float]
    flags: int = 0
    connect: int = WPT_NO_CONNECT
    reserved: int = 0
    aim: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class Wpt:
    map: str
    nodes: list[WptNode]
    paths: list[list[int]]
    creator: str = ""
    version: int = WPT_VERSION
    # The bot overwrites these fields in place, so an older, longer name can survive past the NUL.
    map_slack: bytes = b""
    creator_slack: bytes = b""
    header_word: int = 0
    flag_priorities: bytes = field(default=bytes([DEFAULT_FLAG_PRIORITY]) * FLAG_PRIORITY_SLOTS)


def _cstr(raw: bytes) -> tuple[str, bytes]:
    text, nul, rest = raw.partition(b"\0")
    if not nul:
        raise ValueError(f"unterminated string field {raw[:16]!r}...")
    return text.decode("latin-1"), rest.rstrip(b"\0")


def _cfield(text: str, slack: bytes, size: int, what: str) -> bytes:
    raw = text.encode("latin-1") + b"\0" + slack
    if len(raw) > size or b"\0" in text.encode("latin-1"):
        raise ValueError(f"{what} {text!r} does not fit in {size - 1} bytes")
    return raw.ljust(size, b"\0")


def decode_wpt(data: bytes) -> Wpt:
    """Header, then one fixed record per node, then each node's outgoing paths in node order
    (a u16 count and that many u16 targets), then the version-3 flag priorities."""
    if len(data) < _WPT_HEADER.size:
        raise ValueError("shorter than a waypoint header")
    magic, version, header_word, count, map_raw, creator_raw = _WPT_HEADER.unpack_from(data)
    if magic != WPT_MAGIC:
        raise ValueError(f"not a new_bot waypoint file (magic {magic!r})")
    if version not in (2, WPT_VERSION):
        raise ValueError(f"unknown waypoint version {version}")
    if count < 0:
        raise ValueError(f"negative node count {count}")
    off = _WPT_HEADER.size
    nodes = []
    for _ in range(count):
        if off + _WPT_NODE.size > len(data):
            raise ValueError("truncated in the node records")
        flags, connect, reserved, *rest = _WPT_NODE.unpack_from(data, off)
        nodes.append(WptNode(tuple(rest[:3]), flags, connect, reserved, tuple(rest[3:])))
        off += _WPT_NODE.size
    paths = []
    for i in range(count):
        if off + 2 > len(data):
            raise ValueError("truncated in the path lists")
        (n,) = struct.unpack_from("<H", data, off)
        if off + 2 + 2 * n > len(data):
            raise ValueError("truncated in the path lists")
        targets = list(struct.unpack_from(f"<{n}H", data, off + 2))
        if any(t >= count for t in targets):
            raise ValueError(f"node {i} has a path to a node that does not exist")
        paths.append(targets)
        off += 2 + 2 * n
    priorities = data[off:]
    if len(priorities) != (FLAG_PRIORITY_SLOTS if version == WPT_VERSION else 0):
        raise ValueError(f"{len(priorities)} bytes after the path lists for version {version}")
    (map_name, map_slack), (creator, creator_slack) = _cstr(map_raw), _cstr(creator_raw)
    return Wpt(map_name, nodes, paths, creator, version, map_slack, creator_slack,
               header_word, bytes(priorities))


def encode_wpt(wpt: Wpt) -> bytes:
    if len(wpt.paths) != len(wpt.nodes):
        raise ValueError("one path list per node")
    if len(wpt.flag_priorities) != (FLAG_PRIORITY_SLOTS if wpt.version == WPT_VERSION else 0):
        raise ValueError(f"wrong flag priority length for version {wpt.version}")
    out = bytearray(_WPT_HEADER.pack(WPT_MAGIC, wpt.version, wpt.header_word, len(wpt.nodes),
                                     _cfield(wpt.map, wpt.map_slack, 32, "map name"),
                                     _cfield(wpt.creator, wpt.creator_slack, 64, "creator")))
    for n in wpt.nodes:
        out += _WPT_NODE.pack(n.flags, n.connect, n.reserved, *n.origin, *n.aim)
    for targets in wpt.paths:
        if any(not 0 <= t < len(wpt.nodes) for t in targets):
            raise ValueError("a path names a node that does not exist")
        out += struct.pack(f"<H{len(targets)}H", len(targets), *targets)
    out += wpt.flag_priorities
    return bytes(out)


def wpt_from_graph(graph: dict) -> Wpt:
    """Every node NEUTRAL with no type bits: new_bot has no door or spawn type, and a goal
    type (flag, guard) would give the bot somewhere to walk to off the drive's spot."""
    adj = _adjacency(graph)
    nodes = [WptNode(tuple(float(c) for c in n["origin"])) for n in graph["nodes"]]
    return Wpt(graph["map"], nodes, [sorted(adj[i]) for i in range(len(nodes))], WPT_CREATOR)


def graph_from_wpt(wpt: Wpt) -> dict:
    """The JSON graph's geometry back out of a `.wpt`; paths must be two-way."""
    edges = set()
    for a, targets in enumerate(wpt.paths):
        for b in targets:
            if a not in wpt.paths[b]:
                raise ValueError(f"path {a}->{b} is one-way")
            edges.add((min(a, b), max(a, b)))
    return {"map": wpt.map, "origins": [list(n.origin) for n in wpt.nodes],
            "edges": sorted([list(e) for e in edges])}


def encode_graph(graph: dict) -> bytes:
    return encode_wpt(wpt_from_graph(graph))


def door_side(p) -> str:
    """'south' or 'north' of the closed leaf's line, inside its sweep; '' outside it."""
    dx, dy = p[0] - HINGE[0], p[1] - HINGE[1]
    if math.hypot(dx, dy) > SWEEP_RADIUS or dx < 0:
        return ""
    return "south" if dy < 0 else "north"


def structural_problems(graph: dict) -> list[str]:
    problems = []
    nodes = graph["nodes"]
    if graph.get("map") != MAP or graph.get("map_md5") != MAP_MD5:
        problems.append(f"graph is for {graph.get('map')} {graph.get('map_md5')}, not {MAP} {MAP_MD5}")
    if graph.get("door_entity") != DOOR_ENTITY or tuple(graph.get("hinge", ())) != HINGE:
        problems.append("graph names a different door")
    for a, b in graph["edges"]:
        if not (0 <= a < len(nodes) and 0 <= b < len(nodes)) or a == b:
            problems.append(f"edge {a}-{b} names no pair of nodes")
            return problems
        length = math.dist(nodes[a]["origin"], nodes[b]["origin"])
        if length > MAX_EDGE:
            problems.append(f"edge {a}-{b} is {length:.0f} units, over {MAX_EDGE:.0f}")
    adj = _adjacency(graph)
    if len(_reachable(adj, 0)) != len(nodes):
        problems.append("the graph is not connected")
    door = [i for i, n in enumerate(nodes) if "door" in n["flags"]]
    if len(door) != 1:
        problems.append(f"expected one door node, found {len(door)}")
        return problems
    d = door[0]
    sides = {door_side(nodes[n]["origin"]) for n in adj[d]}
    if not {"south", "north"} <= sides:
        problems.append("the door node is not joined to a swept-area node on both sides")
    goals = [i for i, n in enumerate(nodes) if "goal" in n["flags"]]
    if not goals:
        problems.append("no goal node")
    else:
        # Every route from the spawn end to the goal must cross the doorway.
        cut = {k: v - {d} for k, v in adj.items() if k != d}
        if goals[0] in _reachable(cut, 0):
            problems.append("the goal is reachable without crossing the doorway")
    return problems


def map_problems(graph: dict, bsp: Bsp) -> list[str]:
    w = walker(bsp)
    nodes = [tuple(n["origin"]) for n in graph["nodes"]]
    problems = [f"node {i} {p} is not a standing origin" for i, p in enumerate(nodes)
                if not w.standing(p)]
    for a, b in graph["edges"]:
        if not (w.walkable(nodes[a], nodes[b]) and w.walkable(nodes[b], nodes[a])):
            problems.append(f"edge {a}-{b} is not walkable")
    for s in allied_spawns(bsp):
        if not any(math.dist(s, p) <= MAX_EDGE and w.walkable(s, p) for p in nodes):
            problems.append(f"allied spawn {s} reaches no node")
    # The leaf must actually close across the doorway node, or the route never meets the door.
    closed = Walker(bsp)
    door = next(i for i, n in enumerate(graph["nodes"]) if "door" in n["flags"])
    if not closed.solid(nodes[door]):
        problems.append("the doorway node is clear with the door closed; it is not door 241's doorway")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["generate", "encode", "validate"])
    ap.add_argument("--bsp", type=Path)
    ap.add_argument("--graph", type=Path, default=GRAPH)
    ap.add_argument("--wpt", type=Path, default=WPT)
    args = ap.parse_args(argv)
    bsp = None
    if args.bsp:
        if bsp_md5(args.bsp) != MAP_MD5:
            print(f"{args.bsp} is not the {MAP} build ({MAP_MD5})", file=sys.stderr)
            return 2
        bsp = Bsp(args.bsp)
    if args.command == "generate":
        if bsp is None:
            ap.error("generate needs --bsp")
        graph = generate(bsp)
        args.graph.parent.mkdir(parents=True, exist_ok=True)
        with open(args.graph, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(graph, fh, indent=1)
            fh.write("\n")
        print(f"{args.graph}: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges")
    graph = json.loads(args.graph.read_text(encoding="utf-8"))
    if args.command == "encode":
        args.wpt.write_bytes(encode_graph(graph))
        print(f"{args.wpt}: {args.wpt.stat().st_size} bytes")
    problems = structural_problems(graph) + (map_problems(graph, bsp) if bsp else [])
    if not args.wpt.is_file():
        problems.append(f"{args.wpt} is missing; run encode")
    elif args.wpt.read_bytes() != encode_graph(graph):
        problems.append(f"{args.wpt} is not what encode produces from {args.graph}; run encode")
    for p in problems:
        print("FAIL", p)
    print(f"{len(problems)} problem(s){'' if bsp else ' (structural only, no --bsp)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
