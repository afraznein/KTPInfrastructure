"""Sunday playoffs — single-elimination championship + a consolation lower
bracket for final standings, auto-fed from group standings.

The layout scales to the number of teams that played Saturday. 10, 11 and 12
use the hand-built layouts below: an 8-team main bracket (QF→SF→Final), the top
seeds bye, and the rest play a Play-in to fill the remaining QF slots. Any other
field gets generated_layout(), which applies the same rule at the nearest power
of two. A parallel consolation bracket plays the eliminated teams down to a
complete 1..N final ranking and never feeds back into the championship.

Slot sources: 'seed:N' = group rank N, 'W:KEY' = winner of KEY, 'L:KEY' = loser.
The active team count is frozen into lan_settings ('playoff_team_count') when the
bracket is generated; before that the page previews the shape for the current
team count (defaulting to 10). Every read and write here is the running
edition's; earlier editions' brackets stay in the table untouched."""
from __future__ import annotations

import json
from functools import lru_cache

from . import event_field
from . import stations as stations_mod
from .config import edition
from .schedule import MAX_TEAMS, MIN_TEAMS

BEST_OF = 3                       # default series length


def wins_for(best_of: int) -> int:
    return best_of // 2 + 1


def _m(key, brk, stage, slot, a, b, best_of, label):
    return {"key": key, "bracket": brk, "stage": stage, "slot": slot,
            "a": a, "b": b, "best_of": best_of, "label": label}


# ── per-count layouts ────────────────────────────────────────────────────
# Each layout: ordered match list, the placement spec (place -> source), the
# consolation view groups, and per-match start times. Play-in is BO1; the
# championship and the lower-bracket rounds that give eliminated teams a real
# series are BO3; the 3/4·5/6·7/8 deciders are BO1 so the Final stands alone.

# Lower semis mirror the upper bracket (LS1=QF1+QF2, LS2=QF3+QF4) so each draws
# one loser per half; pairing QF1+QF4 instead strands a higher seed in the 7/8.
# N=10 — seeds 1-6 bye, 7-10 play in.
_L10 = {
    "matches": [
        _m("PI1", "upper", "PI", 1, "seed:7", "seed:10", 1, "Play-in 1"),
        _m("PI2", "upper", "PI", 2, "seed:8", "seed:9",  1, "Play-in 2"),
        _m("QF1", "upper", "QF", 1, "seed:1", "W:PI2", 3, "Quarterfinal 1"),
        _m("QF2", "upper", "QF", 2, "seed:4", "seed:5", 3, "Quarterfinal 2"),
        _m("QF3", "upper", "QF", 3, "seed:3", "seed:6", 3, "Quarterfinal 3"),
        _m("QF4", "upper", "QF", 4, "seed:2", "W:PI1", 3, "Quarterfinal 4"),
        _m("SF1", "upper", "SF", 1, "W:QF1", "W:QF2", 3, "Semifinal 1"),
        _m("SF2", "upper", "SF", 2, "W:QF3", "W:QF4", 3, "Semifinal 2"),
        _m("F",   "upper", "F",  1, "W:SF1", "W:SF2", 3, "Final"),
        _m("P34",  "placement", "P34",  1, "L:SF1", "L:SF2", 1, "3rd / 4th place"),
        _m("LS1",  "placement", "LS",   1, "L:QF1", "L:QF2", 3, "Lower Semifinal 1"),
        _m("LS2",  "placement", "LS",   2, "L:QF3", "L:QF4", 3, "Lower Semifinal 2"),
        _m("P56",  "placement", "P56",  1, "W:LS1", "W:LS2", 1, "5th / 6th place"),
        _m("P78",  "placement", "P78",  1, "L:LS1", "L:LS2", 1, "7th / 8th place"),
        _m("P910", "placement", "P910", 1, "L:PI1", "L:PI2", 3, "9th / 10th place"),
    ],
    "placement": [(1, "W:F"), (2, "L:F"), (3, "W:P34"), (4, "L:P34"),
                  (5, "W:P56"), (6, "L:P56"), (7, "W:P78"), (8, "L:P78"),
                  (9, "W:P910"), (10, "L:P910")],
    "consolation_groups": [
        {"title": "9th / 10th · play-in losers", "mkeys": ["P910"]},
        {"title": "Lower semifinals · QF losers", "mkeys": ["LS1", "LS2"]},
        {"title": "Placement finals · 3/4 · 5/6 · 7/8", "mkeys": ["P34", "P56", "P78"]},
    ],
    "times": {
        "PI1": "11:00 AM", "PI2": "11:00 AM",
        "QF1": "12:00 PM", "QF2": "12:00 PM", "QF3": "12:00 PM", "QF4": "12:00 PM", "P910": "12:00 PM",
        "SF1": "3:30 PM", "SF2": "3:30 PM", "LS1": "3:30 PM", "LS2": "3:30 PM",
        "P34": "7:30 PM", "P56": "7:30 PM", "P78": "7:30 PM",
        "F": "8:30 PM",
    },
}

# N=11 — seeds 1-5 bye, 6-11 play in (3 matches). The three play-in losers
# settle 9/10/11 via a 3-team mini-bracket. The BEST of them (L:PI3, off the
# 8v9 play-in) takes the bye; byeing L:PI1 would strand a 9 or 10 seed in 11th.
_L11 = {
    "matches": [
        _m("PI1", "upper", "PI", 1, "seed:6", "seed:11", 1, "Play-in 1"),
        _m("PI2", "upper", "PI", 2, "seed:7", "seed:10", 1, "Play-in 2"),
        _m("PI3", "upper", "PI", 3, "seed:8", "seed:9",  1, "Play-in 3"),
        _m("QF1", "upper", "QF", 1, "seed:1", "W:PI3", 3, "Quarterfinal 1"),
        _m("QF2", "upper", "QF", 2, "seed:4", "seed:5", 3, "Quarterfinal 2"),
        _m("QF3", "upper", "QF", 3, "seed:2", "W:PI2", 3, "Quarterfinal 3"),
        _m("QF4", "upper", "QF", 4, "seed:3", "W:PI1", 3, "Quarterfinal 4"),
        _m("SF1", "upper", "SF", 1, "W:QF1", "W:QF2", 3, "Semifinal 1"),
        _m("SF2", "upper", "SF", 2, "W:QF3", "W:QF4", 3, "Semifinal 2"),
        _m("F",   "upper", "F",  1, "W:SF1", "W:SF2", 3, "Final"),
        _m("P34",  "placement", "P34",  1, "L:SF1", "L:SF2", 1, "3rd / 4th place"),
        _m("LS1",  "placement", "LS",   1, "L:QF1", "L:QF2", 3, "Lower Semifinal 1"),
        _m("LS2",  "placement", "LS",   2, "L:QF3", "L:QF4", 3, "Lower Semifinal 2"),
        _m("P56",  "placement", "P56",  1, "W:LS1", "W:LS2", 1, "5th / 6th place"),
        _m("P78",  "placement", "P78",  1, "L:LS1", "L:LS2", 1, "7th / 8th place"),
        _m("P11",  "placement", "P11",  1, "L:PI1", "L:PI2", 1, "11th-place match"),
        _m("P910", "placement", "P910", 1, "L:PI3", "W:P11", 3, "9th / 10th place"),
    ],
    "placement": [(1, "W:F"), (2, "L:F"), (3, "W:P34"), (4, "L:P34"),
                  (5, "W:P56"), (6, "L:P56"), (7, "W:P78"), (8, "L:P78"),
                  (9, "W:P910"), (10, "L:P910"), (11, "L:P11")],
    "consolation_groups": [
        {"title": "11th place · play-in losers", "mkeys": ["P11"]},
        {"title": "9th / 10th", "mkeys": ["P910"]},
        {"title": "Lower semifinals · QF losers", "mkeys": ["LS1", "LS2"]},
        {"title": "Placement finals · 3/4 · 5/6 · 7/8", "mkeys": ["P34", "P56", "P78"]},
    ],
    "times": {
        "PI1": "11:00 AM", "PI2": "11:00 AM", "PI3": "11:00 AM",
        "QF1": "12:00 PM", "QF2": "12:00 PM", "QF3": "12:00 PM", "QF4": "12:00 PM", "P11": "12:00 PM",
        "SF1": "3:30 PM", "SF2": "3:30 PM", "LS1": "3:30 PM", "LS2": "3:30 PM", "P910": "3:30 PM",
        "P34": "7:30 PM", "P56": "7:30 PM", "P78": "7:30 PM",
        "F": "8:30 PM",
    },
}

# N=12 — seeds 1-4 bye, 5-12 play in (4 matches). The four play-in losers run a
# clean lower play-in bracket mirroring the QF losers, settling 9/10 and 11/12.
_L12 = {
    "matches": [
        _m("PI1", "upper", "PI", 1, "seed:5", "seed:12", 1, "Play-in 1"),
        _m("PI2", "upper", "PI", 2, "seed:6", "seed:11", 1, "Play-in 2"),
        _m("PI3", "upper", "PI", 3, "seed:7", "seed:10", 1, "Play-in 3"),
        _m("PI4", "upper", "PI", 4, "seed:8", "seed:9",  1, "Play-in 4"),
        _m("QF1", "upper", "QF", 1, "seed:1", "W:PI4", 3, "Quarterfinal 1"),
        _m("QF2", "upper", "QF", 2, "seed:4", "W:PI1", 3, "Quarterfinal 2"),
        _m("QF3", "upper", "QF", 3, "seed:2", "W:PI3", 3, "Quarterfinal 3"),
        _m("QF4", "upper", "QF", 4, "seed:3", "W:PI2", 3, "Quarterfinal 4"),
        _m("SF1", "upper", "SF", 1, "W:QF1", "W:QF2", 3, "Semifinal 1"),
        _m("SF2", "upper", "SF", 2, "W:QF3", "W:QF4", 3, "Semifinal 2"),
        _m("F",   "upper", "F",  1, "W:SF1", "W:SF2", 3, "Final"),
        _m("P34",   "placement", "P34",   1, "L:SF1", "L:SF2", 1, "3rd / 4th place"),
        _m("LS1",   "placement", "LS",    1, "L:QF1", "L:QF2", 3, "Lower Semifinal 1"),
        _m("LS2",   "placement", "LS",    2, "L:QF3", "L:QF4", 3, "Lower Semifinal 2"),
        _m("P56",   "placement", "P56",   1, "W:LS1", "W:LS2", 1, "5th / 6th place"),
        _m("P78",   "placement", "P78",   1, "L:LS1", "L:LS2", 1, "7th / 8th place"),
        _m("LPI1",  "placement", "LPI",   1, "L:PI1", "L:PI4", 3, "Lower Play-in 1"),
        _m("LPI2",  "placement", "LPI",   2, "L:PI2", "L:PI3", 3, "Lower Play-in 2"),
        _m("P910",  "placement", "P910",  1, "W:LPI1", "W:LPI2", 3, "9th / 10th place"),
        _m("P1112", "placement", "P1112", 1, "L:LPI1", "L:LPI2", 1, "11th / 12th place"),
    ],
    "placement": [(1, "W:F"), (2, "L:F"), (3, "W:P34"), (4, "L:P34"),
                  (5, "W:P56"), (6, "L:P56"), (7, "W:P78"), (8, "L:P78"),
                  (9, "W:P910"), (10, "L:P910"), (11, "W:P1112"), (12, "L:P1112")],
    "consolation_groups": [
        {"title": "Lower play-in · 9th–12th", "mkeys": ["LPI1", "LPI2"]},
        {"title": "9/10 · 11/12", "mkeys": ["P910", "P1112"]},
        {"title": "Lower semifinals · QF losers", "mkeys": ["LS1", "LS2"]},
        {"title": "Placement finals · 3/4 · 5/6 · 7/8", "mkeys": ["P34", "P56", "P78"]},
    ],
    "times": {
        "PI1": "11:00 AM", "PI2": "11:00 AM", "PI3": "11:00 AM", "PI4": "11:00 AM",
        "QF1": "12:00 PM", "QF2": "12:00 PM", "QF3": "12:00 PM", "QF4": "12:00 PM",
        "LPI1": "12:00 PM", "LPI2": "12:00 PM",
        "SF1": "3:30 PM", "SF2": "3:30 PM", "LS1": "3:30 PM", "LS2": "3:30 PM",
        "P910": "3:30 PM", "P1112": "3:30 PM",
        "P34": "7:30 PM", "P56": "7:30 PM", "P78": "7:30 PM",
        "F": "8:30 PM",
    },
}

LAYOUTS = {10: _L10, 11: _L11, 12: _L12}

# Used only by an edition with no evening Play-in whose servers cover the
# hand-built layout; see hand_times().
# Sunday block timetable — the published Sunday clock. The .ics feed derives from
# here, so a block time changes in ONE place; each layout's per-match 'times' must
# agree with it (drift here is what put the old schedule in the calendar feed).
# ⚠ Keep slots in "H:MM AM/PM – H:MM AM/PM" form: ics.py parses them.
SUNDAY_TIMETABLE = [
    ("11:00 AM – 12:00 PM", "Play-in (BO1)", "round"),
    ("12:00 PM – 3:00 PM",  "Quarterfinals (BO3)", "round"),
    ("3:00 PM – 3:30 PM",   "Buffer", "break"),
    ("3:30 PM – 6:30 PM",   "Semifinals (BO3)", "round"),
    ("6:30 PM – 7:30 PM",   "Food break", "break"),
    ("7:30 PM – 8:30 PM",   "Placement finals (3/4, 5/6, 7/8)", "round"),
    ("8:30 PM – 11:30 PM",  "Final (BO3)", "round"),
]

# get_bracket() orders rows by this stage sequence (covers every hand-built layout).
STAGE_ORDER = ["PI", "QF", "SF", "F", "P34", "LS", "P56", "P78", "LPI", "P11", "P910", "P1112"]


# ── generated layouts (every field outside 10-12) ────────────────────────
def seed_slot_order(size: int) -> list[int]:
    """Standard bracket order: 1 meets the lowest seed and 1v2 can only be the Final."""
    order = [1, 2]
    while len(order) < size:
        mirror = len(order) * 2 + 1
        order = [x for seed in order for x in (seed, mirror - seed)]
    return order


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


_ROUND_NAMES = {0: ("F", "Final"), 1: ("SF", "Semifinal"), 2: ("QF", "Quarterfinal")}


def _clock(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h % 24 < 12 else 'PM'}"


_STAGE_TITLES = {"PI": "Play-in", "QF": "Quarterfinals", "SF": "Semifinals", "F": "Final"}


def stage_title(stage: str) -> str:
    return _STAGE_TITLES.get(stage) or f"Round of {stage[1:]}"


TICK = 30  # minutes; the finest step a block can start on


def _sunday_plan(matches: list[dict], capacity: int, skip=(), buffer: int = 0,
                 break_blocks: bool = True):
    """Per-match start times and the block timetable, an hour per map.

    Championship rounds start together, `buffer` minutes apart; a food break
    follows the semifinals, and with break_blocks no match plays through it;
    placement matches take free stations as soon as their feeders finish; the
    Final runs alone at the end. Stages in `skip` were played on an earlier day,
    so a match they feed may start at once. The day starts at 11 AM, or earlier
    (never before 8 AM) when the Final would run past 11:30 PM."""
    by = {m["key"]: m for m in matches}
    start, busy = {}, {}

    def dur(m):
        return 60 * m["best_of"]

    def ticks(t, d):
        return range(t // TICK, (t + d) // TICK)

    def take(t, d):
        for x in ticks(t, d):
            busy[x] = busy.get(x, 0) + 1

    def fits(t, d):
        return all(busy.get(x, 0) < capacity for x in ticks(t, d))

    t, rows = 0, []
    stages = list(dict.fromkeys(m["stage"] for m in matches if m["bracket"] == "upper"
                                and m["key"] != "F" and m["stage"] not in skip))
    for i, stage in enumerate(stages):
        if i and buffer:
            rows.append((t, t + buffer, "Buffer", "break"))
            t += buffer
        ms = [m for m in matches if m["stage"] == stage]
        d = max(m["best_of"] for m in ms)
        # A round wider than the servers plays in waves; the next round waits for the last.
        for m in ms:
            h = t
            while not fits(h, dur(m)):
                h += 60
            start[m["key"]] = h
            take(h, dur(m))
        end = max(start[m["key"]] + dur(m) for m in ms)
        rows.append((t, end, f"{stage_title(stage)} (BO{d})", "round"))
        t = end
    food = t
    if break_blocks:
        for x in ticks(food, 60):
            busy[x] = capacity
    rows.append((food, food + 60, "Food break", "break"))
    placed = [m for m in matches if m["bracket"] != "upper"]
    for m in placed:
        feeders = [src.split(":")[1] for src in (m["a"], m["b"]) if not src.startswith("seed:")]
        h = max((start[f] + dur(by[f]) for f in feeders if by[f]["stage"] not in skip), default=0)
        while not fits(h, dur(m)):
            h += 60
        start[m["key"]] = h
        take(h, dur(m))
    if placed:
        lo = min(start[m["key"]] for m in placed)
        hi = max(start[m["key"]] + dur(m) for m in placed)
        rows.append((lo, hi, "Placement matches (free stations)", "round"))
    if "F" in by:
        start["F"] = max(food + 60, max(start[k] + dur(by[k]) for k in start))
        rows.append((start["F"], start["F"] + dur(by["F"]), f"Final (BO{by['F']['best_of']})", "round"))
    end = max(r[1] for r in rows)
    clock0 = max(8 * 60, min(11 * 60, 23 * 60 + 30 - end))
    at = lambda m: _clock(clock0 + m)  # noqa: E731
    rows.sort(key=lambda r: (r[0], r[3] != "break"))
    return ({k: at(h) for k, h in start.items()},
            [(f"{at(lo)} – {at(hi)}", label, kind) for lo, hi, label, kind in rows])


def generated_layout(n: int, capacity: int | None = None) -> dict:
    """A full layout for any n-team field, built on the hand-built layouts' rules.

    Main bracket = the largest power of two that fits. Seeds past the byes pair
    off in a BO1 Play-in (best remaining v worst), and the bracket follows the
    standard seed order. Every loser group is re-seeded best-v-worst by expected
    seed and played down to exact places, so the result is a complete 1..N.
    Timed for `capacity` matches at once; None is the edition's seat total alone."""
    from . import stations
    return _generated_layout(n, stations.seat_capacity() if capacity is None else capacity)


@lru_cache(maxsize=None)
def _generated_layout(n: int, capacity: int) -> dict:
    if not MIN_TEAMS <= n <= MAX_TEAMS:
        raise ValueError(f"Sunday supports {MIN_TEAMS}–{MAX_TEAMS} teams.")
    size = 1 << (n.bit_length() - 1)
    playins = n - size
    byes = size - playins
    matches, placement = [], []
    groups: dict[tuple[str, int], list[str]] = {}
    by: dict[str, dict] = {}

    def add(m):
        matches.append(m)
        by[m["key"]] = m

    def strength(src: str) -> float:
        kind, ref = src.split(":")
        if kind == "seed":
            return int(ref)
        a, b = strength(by[ref]["a"]), strength(by[ref]["b"])
        return min(a, b) if kind == "W" else max(a, b)

    pi_of_seed = {}
    for i in range(playins):
        hi, lo = byes + 1 + i, n - i
        key = f"PI{i + 1}"
        add(_m(key, "upper", "PI", i + 1, f"seed:{hi}", f"seed:{lo}", 1, f"Play-in {i + 1}"))
        pi_of_seed[hi] = key

    entrants = [f"seed:{s}" if s <= byes else f"W:{pi_of_seed[s]}" for s in seed_slot_order(size)]
    depth = size.bit_length() - 2
    losers = []
    while depth >= 0:
        stage, word = _ROUND_NAMES.get(depth, (f"R{2 ** (depth + 1)}", f"Round of {2 ** (depth + 1)}"))
        nxt, lost = [], []
        for j in range(len(entrants) // 2):
            key = stage if depth == 0 else (f"{stage}{j + 1}" if depth <= 2 else f"{stage}-{j + 1}")
            label = word if depth == 0 else f"{word} {j + 1}" if depth <= 2 else f"{word} · {j + 1}"
            add(_m(key, "upper", stage, j + 1, entrants[2 * j], entrants[2 * j + 1], 3, label))
            nxt.append(f"W:{key}")
            lost.append(f"L:{key}")
        losers.append((depth, lost))
        entrants = nxt
        depth -= 1

    def classify(sources: list[str], base: int, tier: str, level: int = 1):
        k = len(sources)
        last = base + k - 1
        if k == 1:
            placement.append((base, sources[0]))
            return
        ranked = sorted(sources, key=lambda s: (strength(s), sources.index(s)))
        if k == 2:
            key = f"P{base}{base + 1}"
            add(_m(key, "placement", key, 1, ranked[0], ranked[1], 1,
                   f"{_ordinal(base)} / {_ordinal(base + 1)} place"))
            placement.extend([(base, f"W:{key}"), (base + 1, f"L:{key}")])
            groups.setdefault((tier, level), []).append(key)
            return
        top = 1 << (k.bit_length() - 1)
        extra = k - top
        stage = f"C{base}-{last}"
        seated, play = (ranked[:top - extra], ranked[top - extra:]) if extra else ([], ranked)
        # Mirrors the hand layouts: QF losers get a real series, everything else is BO1.
        best_of = 3 if (base, k) == (5, 4) else 1
        keys = []
        for j in range(len(play) // 2):
            key = f"{stage}.{j + 1}"
            add(_m(key, "placement", stage, j + 1, play[j], play[-1 - j], best_of,
                   f"Places {base}–{last} · {j + 1}"))
            keys.append(key)
        groups.setdefault((tier, level), []).extend(keys)
        classify(seated + [f"W:{k_}" for k_ in keys], base, tier, level + 1)
        classify([f"L:{k_}" for k_ in keys], base + len(seated) + len(keys), tier, level + 1)

    placement.extend([(1, "W:F"), (2, "L:F")])
    tiers = []
    if playins:
        tiers.append((f"Places {size + 1}–{n} · Play-in losers", [f"L:PI{i + 1}" for i in range(playins)], size + 1))
    for depth, lost in losers:
        if depth:
            word = _ROUND_NAMES.get(depth, (None, f"Round of {2 ** (depth + 1)}"))[1]
            tiers.append((f"Places {2 ** depth + 1}–{2 ** (depth + 1)} · {word} losers", lost, 2 ** depth + 1))
    for title, lost, base in tiers:
        classify(lost, base, title)
    placement.sort()

    times, timetable = _sunday_plan(matches, capacity)
    return {
        "matches": matches,
        "placement": placement,
        "consolation_groups": [
            {"title": f"Round {level}", "tier": tier, "mkeys": keys}
            for (tier, level), keys in groups.items()],
        "times": times,
        "timetable": timetable,
        "byes": byes if playins else 0,
        "stage_order": list(dict.fromkeys(m["stage"] for m in matches)),
    }


def _minutes(clock: str) -> int:
    h, rest = clock.strip().split(":")
    m, half = rest.split()
    return (int(h) % 12 + (12 if half == "PM" else 0)) * 60 + int(m)


def peak_matches(layout: dict) -> int:
    """The most matches a layout's clock runs at once."""
    best = {m["key"]: m["best_of"] for m in layout["matches"]}
    spans = [(_minutes(t), _minutes(t) + 60 * best[k]) for k, t in layout["times"].items()]
    return max(sum(1 for s, e in spans if s <= at < e) for at, _e in spans)


@lru_cache(maxsize=None)
def _retimed(n: int, capacity: int) -> dict:
    times, timetable = _sunday_plan(LAYOUTS[n]["matches"], capacity)
    return {**LAYOUTS[n], "times": times, "timetable": timetable}


def _first_round():
    from . import event_format
    return event_format.current().first_round


def _has_playin(n: int) -> bool:
    return n in LAYOUTS or n != 1 << (n.bit_length() - 1)


def hand_times(n: int, capacity: int | None = None) -> bool:
    """Whether a hand-built layout keeps its published clock: it does unless it
    would run more matches at once than there are servers, or the edition plays
    its Play-in the night before."""
    return (n in LAYOUTS and _first_round() is None
            and (capacity is None or capacity >= peak_matches(LAYOUTS[n])))


@lru_cache(maxsize=None)
def _eve_layout(n: int, capacity: int, first, buffer: int) -> dict:
    """The layout with its Play-in moved to the group day's evening at `first`'s
    length, and the playoff day timed without it."""
    base = LAYOUTS[n] if n in LAYOUTS else _generated_layout(n, capacity)
    matches = [dict(m, best_of=first.best_of) if m["stage"] == "PI" else m for m in base["matches"]]
    times, timetable = _sunday_plan(matches, capacity, skip=("PI",), buffer=buffer,
                                    break_blocks=False)
    playin = [m for m in matches if m["stage"] == "PI"]
    eve, length = [], 60 * first.best_of
    for i, m in enumerate(playin):
        at = first.start + (i // capacity) * length
        times[m["key"]] = _clock(at)
        eve.append(at)
    rows = sorted({(a, a + length) for a in eve})
    return {**base, "matches": matches, "times": times, "timetable": timetable,
            "days": {m["key"]: -1 for m in playin},
            "eve": [(a, b, f"Playoffs: Play-in (BO{first.best_of})") for a, b in rows]}


def layout_for(n: int, capacity: int | None = None) -> dict:
    """capacity None is a what-if sized by the edition's seat total; the live field
    passes the edition's servers (stations.capacity())."""
    from . import event_format
    if capacity is None:
        from . import stations
        capacity = stations.seat_capacity()
    fmt = event_format.current()
    if fmt.first_round is not None and _has_playin(n):
        return _eve_layout(n, capacity, fmt.first_round, fmt.playoff_buffer)
    if n not in LAYOUTS:
        return generated_layout(n, capacity)
    return LAYOUTS[n] if hand_times(n, capacity) else _retimed(n, capacity)


def eve_rows(n: int | None = None) -> list[tuple[int, int, str]]:
    """(start, end, label) for playoff blocks played on the group day's evening;
    [] unless the edition moves its Play-in there. n None is the live field."""
    if _first_round() is None:
        return []
    if n is None:
        n, capacity = active_count(), live_capacity()
        return layout_for(n, capacity).get("eve", [])
    return layout_for(n).get("eve", []) if MIN_TEAMS <= n <= MAX_TEAMS else []


def day_offset(mkey: str, layout: dict | None = None) -> int:
    """Days from the playoff day this series plays on: -1 for an evening Play-in, else 0."""
    return (layout or active_layout()).get("days", {}).get(mkey, 0)


def match_day(mkey: str, days):
    """The date a series starts on, or None until the edition has dates."""
    if days is None:
        return None
    import datetime

    from . import schedule as sched
    return sched.played_on(days.playoffs + datetime.timedelta(days=day_offset(mkey)), match_time(mkey))


def live_capacity() -> int:
    from . import stations
    return stations.capacity()


def sunday_timetable(n: int | None = None, capacity: int | None = None) -> list[tuple[str, str, str]]:
    """The live field's day (servers) when n is None; a field of n is a what-if,
    sized by the seat total, unless a capacity is given."""
    if n is None:
        n, capacity = active_count(), live_capacity()
    elif capacity is None:
        from . import stations
        capacity = stations.seat_capacity()
    if hand_times(n, capacity):
        return SUNDAY_TIMETABLE
    return layout_for(n, capacity)["timetable"]


def bye_count(n: int) -> int:
    """Seeds that skip the Play-in: 16 - n for the hand layouts, 0 with no Play-in."""
    return 16 - n if n in LAYOUTS else layout_for(n)["byes"]


def first_round_name(n: int) -> str:
    """The round the bye seeds enter — the first one after the Play-in."""
    first = next(m for m in layout_for(n)["matches"] if m["stage"] != "PI")
    return {"QF": "Quarterfinals", "SF": "Semifinals", "F": "Final"}.get(
        first["stage"], first["label"].rsplit(" · ", 1)[0])


def format_facts(n: int | None = None) -> dict:
    """The weekend's shape for an n-team field, for the pages that explain it."""
    from . import schedule as sched
    if n is None:
        n = sched.team_count()
    n = n if sched.field_ok(n) else 10
    rounds = sched.group_rounds(n)
    playins = n - (1 << (n.bit_length() - 1))
    first = _first_round()
    return {
        "n": n,
        "rounds": rounds,
        "full_round_robin": rounds == (n - 1 if n % 2 == 0 else n),
        # An odd field sits one team out per round, and no team twice.
        "sitting_out": min(rounds, n) if n % 2 else 0,
        # The generator only holds this as a hard rule from nine teams up.
        "top4_apart": n >= 9,
        "byes": bye_count(n) if playins else 0,
        "playin_teams": 2 * playins,
        "first_round": first_round_name(n),
        # The edition may play its Play-in as a series on the group day's evening.
        "playin_bo": first.best_of if first and playins else 1,
        "playin_eve": bool(first and playins),
        "early_rounds": _early_rounds(sched),
        **_day_names(sched),
    }


def _day_names(sched) -> dict[str, str]:
    """The weekday of each part of the event. An edition with no dates reads as
    the usual Friday draft, Saturday groups and Sunday playoffs."""
    import datetime

    from . import ics
    try:
        days = ics.days()
    except Exception:
        days = None
    if days is None:
        return {"draft_day": "Friday", "early_day": "Friday", "group_day": "Saturday", "playoff_day": "Sunday"}
    draft = (days.group - datetime.timedelta(days=1)).strftime("%A")
    early = sorted(set(sched.round_days(days).values()))
    return {
        "draft_day": draft,
        "early_day": " and ".join(d.strftime("%A") for d in early) or draft,
        "group_day": days.group.strftime("%A"),
        "playoff_day": days.playoffs.strftime("%A"),
    }


def _early_rounds(sched) -> list[int]:
    """Group rounds played before the group day, in order; [] on any failure."""
    try:
        return sorted(sched.round_days())
    except Exception:
        return []


# Merged key->meta across all layouts, for label/best_of lookups by callers that
# don't care which count is active. Hand-built layouts win a shared key; read
# best_of from active_by_key(), since a generated layout can differ on it.
BY_KEY = {}
for _lay in LAYOUTS.values():
    for _mm in _lay["matches"]:
        BY_KEY.setdefault(_mm["key"], _mm)
for _n in range(MIN_TEAMS, MAX_TEAMS + 1):
    if _n not in LAYOUTS:
        # Keys do not depend on timing, and importing must not read the database.
        for _mm in _generated_layout(_n, stations_mod.match_capacity())["matches"]:
            BY_KEY.setdefault(_mm["key"], _mm)

BRACKET = _L10["matches"]   # default shape; resolve_slots falls back to this


# ── active-count plumbing ────────────────────────────────────────────────
def active_count() -> int:
    """Frozen playoff team count, or a preview from the current team count."""
    from . import db, seeding
    raw = seeding.get_setting("playoff_team_count")
    if raw:
        try:
            n = int(raw)
            if MIN_TEAMS <= n <= MAX_TEAMS:
                return n
        except ValueError:
            pass
    try:
        cond, params = event_field.where()
        c = db.query_one(f"SELECT COUNT(*) AS c FROM lan_teams WHERE {cond}", params)["c"] or 0
    except Exception:
        return 10
    return 10 if c < MIN_TEAMS else MAX_TEAMS if c > MAX_TEAMS else c


def active_layout() -> dict:
    return layout_for(active_count(), live_capacity())


def stage_order() -> list[str]:
    """STAGE_ORDER plus any stage only a generated layout uses, in layout order."""
    extra = [s for s in active_layout().get("stage_order", []) if s not in STAGE_ORDER]
    return STAGE_ORDER[:4] + [s for s in extra if not s.startswith(("C", "P"))] + STAGE_ORDER[4:] + [
        s for s in extra if s.startswith(("C", "P"))]


def active_matches() -> list[dict]:
    return active_layout()["matches"]


def active_by_key() -> dict[str, dict]:
    return {m["key"]: m for m in active_matches()}


def consolation_groups() -> list[dict]:
    return active_layout()["consolation_groups"]


def placement_spec() -> list[tuple]:
    return active_layout()["placement"]


def match_time(mkey: str):
    """Scheduled start time for a bracket match, or None if unknown."""
    return active_layout()["times"].get(mkey)


# ── pure resolution (no DB; unit-tested) ─────────────────────────────────
def resolve_slots(rank_map: dict[int, int], outcomes: dict[str, tuple],
                  matches: list[dict] | None = None) -> dict[str, tuple]:
    """{rank: team_id} + {mkey: (winner_id, loser_id)} -> {mkey: (a_id, b_id)}.

    A side is None until its source resolves (upstream match undecided).
    `matches` defaults to the 10-team layout so the pure unit tests stay 2-arg."""
    matches = matches if matches is not None else BRACKET

    def side(src):
        if not src:
            return None
        kind, ref = src.split(":")
        if kind == "seed":
            return rank_map.get(int(ref))
        if ref in outcomes:
            w, l = outcomes[ref]
            return w if kind == "W" else l
        return None

    return {m["key"]: (side(m["a"]), side(m["b"])) for m in matches}


# ── DB-backed lifecycle ──────────────────────────────────────────────────
def _rank_map_from_standings():
    from . import db, standings
    from . import schedule as sched
    cond, params = event_field.where()
    teams = db.query_all(f"SELECT id, name, tag, seed FROM lan_teams WHERE {cond}", params)
    matches = sched.get_matches()
    incomplete = (not matches) or any(m["status"] != "final" for m in matches)
    st = standings.compute_standings(teams, matches) if matches else []
    return {r["rank"]: r["team"]["id"] for r in st}, incomplete


def _stored_rank_map() -> dict[int, int]:
    from . import seeding
    raw = seeding.get_setting("playoff_seeds")
    return {int(k): v for k, v in json.loads(raw).items()} if raw else {}


def seeds_moved() -> dict | None:
    """Teams whose group standing no longer matches the seed the bracket was drawn from,
    and whether a series already has a result. None when there is nothing to decide."""
    if not bracket_exists():
        return None
    drawn = {team: rank for rank, team in _stored_rank_map().items()}
    if not drawn:
        return None
    now, _incomplete = _rank_map_from_standings()
    moved = [(team, drawn[team], rank) for rank, team in sorted(now.items())
             if team in drawn and drawn[team] != rank]
    if not moved:
        return None
    from . import db
    names = {t["id"]: t["name"] for t in db.query_all(
        "SELECT id, name FROM lan_teams WHERE edition=%s", (edition(),))}
    return {"played": _played(edition()) > 0,
            "teams": [{"name": names.get(t, "?"), "seed": was, "rank": rank} for t, was, rank in moved]}


def seeds_moved_quietly() -> dict | None:
    """seeds_moved() for a page that must open even when the check cannot run."""
    try:
        return seeds_moved()
    except Exception:
        return None


_PLAYED = ("SELECT COUNT(*) AS c FROM lan_bracket WHERE edition=%s AND (status<>'pending' "
           "OR score_a IS NOT NULL OR score_b IS NOT NULL OR winner_team_id IS NOT NULL)")


def _played(ed: str) -> int:
    """Series with a result, not counting a dropped team's forfeits: those are written
    as soon as the bracket is, and are written again after a rebuild."""
    from . import db, dropped, forfeits
    n = (db.query_one(_PLAYED, (ed,)) or {}).get("c") or 0
    gone = dropped.teams() if n else {}
    if not gone:
        return n
    return n - sum(1 for r in get_bracket() if forfeits.is_forfeit(r) and any(
        t in gone and t != r["winner_team_id"] for t in (r["team_a_id"], r["team_b_id"])))


def generate_bracket(staff_request=None, action: str = "bracket_generate"):
    """Freeze the playoff seeding from final standings and lay out the bracket
    for however many teams played Saturday. Generating replaces this edition's
    bracket, so it refuses once any of its series carries a reported result,
    whichever route asked."""
    from . import admin_audit, db, seeding
    ed = edition()
    if _played(ed):
        raise ValueError(
            "Playoff series already have reported results — regenerating would erase them. "
            "Undo the series results first if you truly mean to rebuild the bracket.")
    rank_map, incomplete = _rank_map_from_standings()
    n = len(rank_map)
    if not MIN_TEAMS <= n <= MAX_TEAMS:
        raise ValueError(f"Need {MIN_TEAMS}–{MAX_TEAMS} ranked teams — generate and play the group stage first.")
    if incomplete:
        raise ValueError("Group stage isn't complete — every group match must be final first.")
    layout = layout_for(n)
    slots = resolve_slots(rank_map, {}, layout["matches"])
    # A veto log belongs to the pairing it was made for, and every pairing is new.
    stmts = [seeding.set_setting_stmt("playoff_seeds", json.dumps(rank_map)),
             seeding.set_setting_stmt("playoff_team_count", n),
             ("DELETE FROM lan_veto WHERE edition=%s", (ed,)),
             ("DELETE FROM lan_bracket WHERE edition=%s", (ed,))]
    for m in layout["matches"]:
        a, b = slots[m["key"]]
        stmts.append((
            "INSERT INTO lan_bracket (edition, bracket, mkey, stage, slot, source_a, source_b, "
            "team_a_id, team_b_id, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending')",
            (ed, m["bracket"], m["key"], m["stage"], m["slot"], m["a"], m["b"], a, b)))
    if staff_request is not None:
        stmts.append(admin_audit.stmt_request(staff_request, action, "bracket", None,
                                              f"{n} teams"))
    db.execute_all(stmts)


def regenerate_bracket(staff_request=None):
    """Re-freeze seeding from current standings (e.g. after an audit-undo fixed a
    Saturday score)."""
    generate_bracket(staff_request, "bracket_regenerate")


def get_bracket(ed: str | None = None) -> list[dict]:
    """One edition's bracket rows, the running one unless named."""
    from . import db
    field = ",".join("'%s'" % s for s in stage_order())
    try:
        return db.query_all(
            f"""
            SELECT b.*, ta.name AS a_name, ta.tag AS a_tag, tb.name AS b_name, tb.tag AS b_tag
            FROM lan_bracket b
            LEFT JOIN lan_teams ta ON ta.id = b.team_a_id
            LEFT JOIN lan_teams tb ON tb.id = b.team_b_id
            WHERE b.edition = %s
            ORDER BY FIELD(b.bracket,'upper','placement'),
                     FIELD(b.stage,{field}), b.slot
            """, (ed or edition(),)
        )
    except Exception:
        return []


def bracket_exists() -> bool:
    return len(get_bracket()) > 0


class SeriesLocked(ValueError):
    """A later series was drawn from this result, so only staff may change it."""


SERIES_LOCKED = ("This series is locked: a series it feeds already has a result. "
                 "Ask staff to correct it.")
# MySQL refuses an UPDATE that reads its own table in a subquery (error 1093)
# unless the read is a derived table it must materialize; the COUNT forces that.
_FED_PLAYED = ("SELECT COUNT(*) AS n FROM lan_bracket d "
               "WHERE d.edition=%s AND (d.source_a IN (%s,%s) OR d.source_b IN (%s,%s)) "
               "AND d.status <> 'pending'")


def _fed_by(mkey: str) -> tuple:
    return (edition(), f"W:{mkey}", f"L:{mkey}", f"W:{mkey}", f"L:{mkey}")


def unlocked(mkey: str) -> tuple[str, tuple]:
    """The lock as a WHERE condition, held in the write itself so a captain's
    report racing a downstream result cannot land after it."""
    return f"NOT EXISTS (SELECT 1 FROM ({_FED_PLAYED}) fed WHERE fed.n > 0)", _fed_by(mkey)


def locked_series(slots) -> set[str]:
    """Keys of the series some later series with a result was fed from."""
    out = set()
    for s in slots:
        if (s.get("status") or "pending") == "pending":
            continue
        for src in (s.get("source_a"), s.get("source_b")):
            if src and src.startswith(("W:", "L:")):
                out.add(src[2:])
    return out


def series_locked(mkey: str) -> bool:
    from . import db
    return db.query_one(
        "SELECT 1 AS x FROM lan_bracket WHERE edition=%s "
        "AND (source_a IN (%s,%s) OR source_b IN (%s,%s)) "
        "AND status <> 'pending' LIMIT 1", _fed_by(mkey)) is not None


def _outcome(row: dict, sa: int, sb: int, best_of: int) -> tuple[int | None, str]:
    """(winner id, status) a series score gives; refuses one the format cannot produce."""
    need = wins_for(best_of)
    if sa > need or sb > need:
        raise ValueError(f"Best-of-{best_of}: a side can win at most {need}.")
    if sa >= need and sb >= need:
        raise ValueError(f"Best-of-{best_of}: only one side can reach {need}. Each map is "
                         "played to a winner (ruleset §1.10).")
    if sa >= need or sb >= need:
        winner = row["team_a_id"] if sa > sb else row["team_b_id"] if sb > sa else None
        return winner, "final" if winner else "live"
    return None, "live" if sa or sb else "pending"


def lost_by_report(mkey: str, sa: int, sb: int) -> list[str]:
    """What saving this score would throw away in later series, a phrase each."""
    row = _decided(mkey)
    if not row:
        return []
    best_of = active_by_key().get(mkey, {}).get("best_of", BEST_OF)
    winner, status = _outcome(row, sa, sb, best_of)
    if winner == row["winner_team_id"]:
        return []
    return _lost(mkey, {"score_a": sa, "score_b": sb, "winner_team_id": winner, "status": status})


def lost_by_forfeit(mkey: str, winner_side: str) -> list[str]:
    from . import forfeits
    row = _decided(mkey)
    winner = forfeits.winner_of(row, winner_side) if row else None
    if not row or winner == row["winner_team_id"]:
        return []
    return _lost(mkey, {"score_a": None, "score_b": None, "status": "final",
                        "winner_team_id": winner})


def _decided(mkey: str) -> dict | None:
    """The series when it already has a winner: only then has it fed a later one."""
    from . import db
    row = db.query_one(
        "SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status "
        "FROM lan_bracket WHERE mkey=%s AND edition=%s", (mkey, edition()))
    return row if row and row["status"] == "final" and row["winner_team_id"] else None


def _lost(mkey: str, new: dict) -> list[str]:
    from . import db
    rows = {r["mkey"]: r for r in db.query_all("SELECT * FROM lan_bracket WHERE edition=%s",
                                               (edition(),))}
    rows[mkey] = dict(rows[mkey], **new)
    plan = plan_dependents(rows, _stored_rank_map(), active_matches())
    paired = [k for k, p in plan.items() if p["was_paired"]]
    vetoed = {r["mkey"] for r in db.query_all(
        "SELECT DISTINCT mkey FROM lan_veto WHERE edition=%s", (edition(),))} if paired else set()
    out = []
    for k, p in plan.items():
        label, r = BY_KEY.get(k, {}).get("label", k), p["before"]
        if p["reset"]:
            was = "forfeit" if r["score_a"] is None else f"{r['score_a']}–{r['score_b']}"
            out.append(f"{label}'s result ({was})")
        elif k in vetoed and p["was_paired"]:
            out.append(f"{label}'s map veto")
    return out


def report_series(mkey: str, sa: int, sb: int, actor=None, staff_request=None):
    """A captain's report, or staff's when `staff_request` is the signed-in
    staff request. Once a series it feeds has a result only staff may change
    it, and that change is also logged as a staff action."""
    from . import admin_audit, audit, db, result_flags
    ed = edition()
    row = db.query_one(
        "SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status "
        "FROM lan_bracket WHERE mkey=%s AND edition=%s", (mkey, ed)
    )
    if not row:
        raise ValueError("No such bracket match.")
    if row["team_a_id"] is None or row["team_b_id"] is None:
        raise ValueError("Both teams for this match aren't determined yet.")
    best_of = active_by_key().get(mkey, {}).get("best_of", BEST_OF)
    winner, status = _outcome(row, sa, sb, best_of)
    locked = series_locked(mkey)
    if locked and staff_request is None:
        raise SeriesLocked(SERIES_LOCKED)
    guard, guard_params, logged, logged_params = "", (), "", ()
    if staff_request is None:
        if not result_flags.may_report("bracket", mkey, row, sa, sb, actor):
            raise result_flags.AlreadyReported(result_flags.REPORTED)
        free, free_params = unlocked(mkey)
        guard = f"{result_flags.UNCHANGED} AND {free}"
        guard_params = (*result_flags.unchanged_params(row), *free_params)
        logged = ("EXISTS (SELECT 1 FROM lan_bracket WHERE mkey=%s AND edition=%s AND score_a=%s "
                  f"AND score_b=%s) AND {free}")
        logged_params = (mkey, ed, sa, sb, *free_params)
    stmts = [
        ("UPDATE lan_bracket SET score_a=%s, score_b=%s, winner_team_id=%s, status=%s "
         "WHERE mkey=%s AND edition=%s" + (f" AND {guard}" if guard else ""),
         (sa, sb, winner, status, mkey, ed, *guard_params)),
        audit.stmt("bracket", mkey, "edit" if row["status"] == "final" else "report",
                   {"a": row["score_a"], "b": row["score_b"], "winner": row["winner_team_id"],
                    "status": row["status"]},
                   {"a": sa, "b": sb, "winner": winner, "status": status}, actor,
                   where=logged, where_params=logged_params),
    ]
    if locked:
        before = "pending" if row["score_a"] is None else f"{row['score_a']}-{row['score_b']}"
        stmts.append(admin_audit.stmt_request(staff_request, "bracket_result_after_downstream",
                                              f"bracket:{mkey}", before, f"{sa}-{sb}"))
    if staff_request is not None:
        stmts += cascade_stmts(mkey, {"score_a": sa, "score_b": sb, "winner_team_id": winner,
                                      "status": status}, actor, staff_request)
    db.execute_all(stmts)
    resolve_dependents()


def record_forfeit(mkey: str, winner_side: str, kind: str, staff_request):
    """Staff: this series was not played and `winner_side` ('a' or 'b') advances.
    A final result with a winner and no score; logged in both logs."""
    from . import admin_audit, audit, db, forfeits
    if kind not in forfeits.KINDS:
        raise ValueError("Forfeit or no-show?")
    ed = edition()
    row = db.query_one(
        "SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status "
        "FROM lan_bracket WHERE mkey=%s AND edition=%s", (mkey, ed))
    if not row:
        raise ValueError("No such bracket match.")
    if row["team_a_id"] is None or row["team_b_id"] is None:
        raise ValueError("Both teams for this match aren't determined yet.")
    winner = forfeits.winner_of(row, winner_side)
    actor = staff_request.session.get("discord_id")
    before = ("pending" if row["status"] != "final" else
              "forfeit" if row["score_a"] is None else f"{row['score_a']}-{row['score_b']}")
    db.execute_all([
        ("UPDATE lan_bracket SET score_a=NULL, score_b=NULL, winner_team_id=%s, status='final' "
         "WHERE mkey=%s AND edition=%s", (winner, mkey, ed)),
        audit.stmt("bracket", mkey, kind,
                   {"a": row["score_a"], "b": row["score_b"], "winner": row["winner_team_id"],
                    "status": row["status"]},
                   {"a": None, "b": None, "winner": winner, "status": "final"}, actor),
        admin_audit.stmt_request(staff_request, "result_forfeit", f"bracket:{mkey}", before,
                                 f"{kind}: team {winner} wins"),
        *cascade_stmts(mkey, {"score_a": None, "score_b": None, "winner_team_id": winner,
                              "status": "final"}, actor, staff_request),
    ])
    resolve_dependents()


def _final_outcomes(rows: dict[str, dict]) -> dict[str, tuple]:
    """{mkey: (winner_id, loser_id)} for matches decided so far."""
    outcomes = {}
    for k, r in rows.items():
        if r["status"] == "final" and r["winner_team_id"]:
            w = r["winner_team_id"]
            l = r["team_a_id"] if w == r["team_b_id"] else r["team_b_id"]
            outcomes[k] = (w, l)
    return outcomes


def _has_result(r: dict) -> bool:
    return ((r.get("status") or "pending") != "pending" or r.get("winner_team_id") is not None
            or r.get("score_a") is not None or r.get("score_b") is not None)


def plan_dependents(rows: dict[str, dict], rank_map: dict[int, int],
                    matches: list[dict]) -> dict[str, dict]:
    """What re-seating the W:/L: slots does to each series whose pairing moves:
    {mkey: {a, b, reset, was_paired, before}}. A series whose teams change loses
    its result, and that can move the series it fed in turn."""
    rows = {k: dict(r) for k, r in rows.items()}
    out: dict[str, dict] = {}
    for _ in range(len(rows) + 1):
        moved = False
        for k, (a, b) in resolve_slots(rank_map, _final_outcomes(rows), matches).items():
            r = rows.get(k)
            if not r or (r["team_a_id"], r["team_b_id"]) == (a, b):
                continue
            p = out.setdefault(k, {"reset": False, "was_paired": False, "before": dict(r)})
            p["was_paired"] |= r["team_a_id"] is not None and r["team_b_id"] is not None
            if _has_result(r):
                p["reset"] = True
                r.update(score_a=None, score_b=None, winner_team_id=None, status="pending")
            r["team_a_id"], r["team_b_id"] = a, b
            p["a"], p["b"] = a, b
            moved = True
        if not moved:
            break
    return out


def _plan_stmts(plan: dict[str, dict], actor, staff_request) -> list:
    from . import admin_audit, audit
    ed = edition()
    stmts = []
    for k, p in plan.items():
        sets = "team_a_id=%s, team_b_id=%s"
        if p["reset"]:
            sets += ", score_a=NULL, score_b=NULL, winner_team_id=NULL, status='pending'"
        if p["was_paired"]:
            sets += ", `map`=NULL"
            stmts.append(("DELETE FROM lan_veto WHERE mkey=%s AND edition=%s", (k, ed)))
        stmts.append((f"UPDATE lan_bracket SET {sets} WHERE mkey=%s AND edition=%s",
                      (p["a"], p["b"], k, ed)))
        if p["reset"]:
            r = p["before"]
            stmts.append(audit.stmt(
                "bracket", k, "reset",
                {"a": r["score_a"], "b": r["score_b"], "winner": r["winner_team_id"],
                 "status": r["status"]},
                {"a": None, "b": None, "winner": None, "status": "pending"}, actor))
            if staff_request is not None:
                was = ("pending" if r["score_a"] is None and r["score_b"] is None
                       else f"{r['score_a']}-{r['score_b']}")
                stmts.append(admin_audit.stmt_request(
                    staff_request, "bracket_reset_upstream", f"bracket:{k}", was, "pending"))
    return stmts


def cascade_stmts(mkey: str, new: dict, actor=None, staff_request=None) -> list:
    """The dependents' writes for a change to `mkey` not yet made, so a staff
    correction and everything it re-seats commit together."""
    from . import db
    rows = {r["mkey"]: r for r in db.query_all("SELECT * FROM lan_bracket WHERE edition=%s",
                                                (edition(),))}
    if mkey in rows:
        rows[mkey] = dict(rows[mkey], **new)
    return _plan_stmts(plan_dependents(rows, _stored_rank_map(), active_matches()),
                       actor, staff_request)


def resolve_dependents(actor=None, staff_request=None):
    """Re-fill W:/L: slots from current final outcomes. Idempotent."""
    from . import db
    rows = {r["mkey"]: r for r in db.query_all("SELECT * FROM lan_bracket WHERE edition=%s",
                                                (edition(),))}
    stmts = _plan_stmts(plan_dependents(rows, _stored_rank_map(), active_matches()),
                        actor, staff_request)
    if stmts:
        db.execute_all(stmts)


def placement_order() -> list[dict]:
    """The active placement spec resolved against final outcomes:
    [{place, team_id, name}] with team_id None where the tier is undecided."""
    from . import db
    rows = {r["mkey"]: r for r in get_bracket()}
    outcomes = _final_outcomes(rows)
    rank_map = _stored_rank_map()
    names = {}
    for r in rows.values():
        if r["team_a_id"]:
            names[r["team_a_id"]] = r["a_name"]
        if r["team_b_id"]:
            names[r["team_b_id"]] = r["b_name"]

    def side(src):
        kind, ref = src.split(":")
        if kind == "seed":
            return rank_map.get(int(ref))
        if ref in outcomes:
            w, l = outcomes[ref]
            return w if kind == "W" else l
        return None

    return [{"place": pl, "team_id": (t := side(src)), "name": names.get(t)}
            for pl, src in placement_spec()]


def source_label(src, by: dict) -> str | None:
    """'W:QF1' -> 'Winner of Quarterfinal 1': who fills a side not yet decided."""
    kind, _, ref = str(src or "").partition(":")
    if kind not in ("W", "L") or not ref:
        return None
    return f"{'Winner' if kind == 'W' else 'Loser'} of {by.get(ref, {}).get('label', ref)}"


def team_bracket(team_id: int) -> list[dict]:
    """This team's Sunday bracket/placement matches, normalized to us/opponent.
    Already in bracket->stage order from get_bracket()."""
    by = active_by_key()
    days = active_layout().get("days", {})
    out = []
    for r in get_bracket():
        if team_id not in (r["team_a_id"], r["team_b_id"]):
            continue
        us_a = r["team_a_id"] == team_id
        m = by.get(r["mkey"], {})
        result = None
        if r["status"] == "final" and r["winner_team_id"]:
            result = "W" if r["winner_team_id"] == team_id else "L"
        out.append({
            "mkey": r["mkey"],
            "label": m.get("label", r["mkey"]),
            "best_of": m.get("best_of", BEST_OF),
            "opponent": r["b_name"] if us_a else r["a_name"],
            "opp_tag": r.get("b_tag") if us_a else r.get("a_tag"),
            "pending": source_label(r.get("source_b") if us_a else r.get("source_a"), by),
            "our_score": r["score_a"] if us_a else r["score_b"],
            "opp_score": r["score_b"] if us_a else r["score_a"],
            "result": result, "station": r["station"], "map": r.get("map"),
            "time": match_time(r["mkey"]), "status": r["status"],
            "day_offset": days.get(r["mkey"], 0),
            "forfeit": result is not None and r["score_a"] is None and r["score_b"] is None,
        })
    return out


def set_station(mkey: str, station):
    """Admin: assign (or clear) the server/station number for a bracket match."""
    from . import db
    db.execute("UPDATE lan_bracket SET station=%s WHERE mkey=%s AND edition=%s",
               (station, mkey, edition()))


def set_map(mkey: str, mapname):
    """Set (or clear) the map(s) for a bracket series — written by the veto on
    completion."""
    from . import db
    db.execute("UPDATE lan_bracket SET `map`=%s WHERE mkey=%s AND edition=%s",
               (mapname, mkey, edition()))
