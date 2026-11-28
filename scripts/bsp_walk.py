"""Walkability queries against a GoldSrc BSP's own clip hulls, for checking bot waypoints.

A point is a player ORIGIN. Clip hull 1 is the world expanded by the standing player box
(16x16 half-width, 36 down, 36 up), so an origin is clear exactly when hull 1 says empty
there, and stands on the floor when the point two units below it is solid. Solid brush
entities (func_wall, doors, breakables) carry their own hull 1 and are tested beside the
world; triggers and func_illusionary are not solid and are ignored.

This is a model of the server's player movement, not pmove: it knows step height and
nothing about friction, ladders, water or jumps, so it accepts only ground a player can
walk across.
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path

CONTENTS_SOLID = -2
STEP = 18.0
STAND_HALF = 36.0
# Brush entities that block a player. func_breakable counts until it is broken.
SOLID_CLASSES = frozenset({"func_wall", "func_door", "func_door_rotating", "func_breakable",
                           "func_button", "func_plat", "func_train", "func_pushable"})


class Bsp:
    def __init__(self, path: str | Path):
        data = Path(path).read_bytes()
        lumps = [struct.unpack_from("<ii", data, 4 + 8 * i) for i in range(15)]
        off, size = lumps[1]
        self.planes = [struct.unpack_from("<4fi", data, off + 20 * i) for i in range(size // 20)]
        off, size = lumps[9]
        self.clip = [struct.unpack_from("<ihh", data, off + 8 * i) for i in range(size // 8)]
        off, size = lumps[14]
        self.models = [struct.unpack_from("<9f4i3i", data, off + 64 * i) for i in range(size // 64)]
        off, size = lumps[0]
        text = data[off:off + size].decode("latin-1")
        self.ents = [dict(re.findall(r'"([^"]*)"\s+"([^"]*)"', block))
                     for block in re.findall(r"\{([^{}]*)\}", text)]

    def contents(self, head: int, p) -> int:
        num = head
        while num >= 0:
            pn, front, back = self.clip[num]
            nx, ny, nz, dist, typ = self.planes[pn]
            d = (p[typ] - dist) if typ < 3 else (nx * p[0] + ny * p[1] + nz * p[2] - dist)
            num = front if d >= 0 else back
        return num


def _vec(text: str | None) -> tuple[float, float, float]:
    if not text:
        return (0.0, 0.0, 0.0)
    x, y, z = (float(v) for v in text.split())
    return (x, y, z)


class Walker:
    """Origin-level solidity and floor tests on hull 1, world plus solid brush entities.

    `ignore` names entity-lump indices treated as open, e.g. a door a bot opens by walking
    into it.
    """

    def __init__(self, bsp: Bsp, ignore: frozenset[int] = frozenset()):
        self.bsp = bsp
        self.world = bsp.models[0][10]
        self.brushes = []
        for i, ent in enumerate(bsp.ents):
            if i in ignore or ent.get("classname") not in SOLID_CLASSES:
                continue
            model = ent.get("model", "")
            if not model.startswith("*"):
                continue
            m = bsp.models[int(model[1:])]
            o = _vec(ent.get("origin"))
            lo = tuple(m[k] + o[k] - (16.0 if k < 2 else STAND_HALF) - 1.0 for k in range(3))
            hi = tuple(m[3 + k] + o[k] + (16.0 if k < 2 else STAND_HALF) + 1.0 for k in range(3))
            self.brushes.append((lo, hi, o, m[10]))

    def solid(self, p) -> bool:
        if self.bsp.contents(self.world, p) == CONTENTS_SOLID:
            return True
        for lo, hi, o, head in self.brushes:
            if all(lo[k] <= p[k] <= hi[k] for k in range(3)):
                if self.bsp.contents(head, (p[0] - o[0], p[1] - o[1], p[2] - o[2])) == CONTENTS_SOLID:
                    return True
        return False

    def standing(self, p) -> bool:
        """Clear here, and on the floor (solid within two units below)."""
        return not self.solid(p) and self.solid((p[0], p[1], p[2] - 2.0))

    def ground(self, x: float, y: float, z: float, reach: float = STEP) -> float | None:
        """The standing origin z nearest `z` within `reach`, in whole units, or None."""
        best = None
        for dz in range(int(reach) + 1):
            for cand in (z - dz, z + dz):
                if self.standing((x, y, cand)):
                    best = cand
                    break
            if best is not None:
                return best
        return None

    def walkable(self, a, b, spacing: float = 4.0) -> bool:
        """Can a player walk the straight line a -> b: clear and grounded throughout, and no
        rise or drop between samples bigger than a step (`ground` reaches no further)."""
        if not (self.standing(a) and self.standing(b)):
            return False
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = max(1, math.ceil(math.hypot(dx, dy) / spacing))
        z = a[2]
        for i in range(1, n + 1):
            t = i / n
            g = self.ground(a[0] + dx * t, a[1] + dy * t, z)
            if g is None:
                return False
            z = g
        return abs(z - b[2]) <= 1.0
