"""Group stage — the seed-balanced schedule: six rounds unless the edition's
format (event_format.py, staff-editable) asks for another count, on the days it gives.

Pairings are by SEED, not team. At six rounds 10, 11, 12 and 14 teams run the
fixed tables below, and 14 has seven-round tables too (round-1 fold, top-4 seeds never meet before round 4, 1v2 closes the day).
Every other field from MIN_TEAMS to MAX_TEAMS is drawn by generated_schedule(),
which holds the same rules. Team names overlay once seeds lock; until then the
page shows seed slots, so it generates fine before the poll."""
from __future__ import annotations

import json
import random
import re
from datetime import date as _date
from datetime import timedelta as _timedelta
from functools import lru_cache
from math import comb

from . import event_field, event_format
from .config import edition

MIN_TEAMS, MAX_TEAMS = 4, 24
GROUP_ROUNDS = 6

# Each round: (seedA, seedB) pairs. Verified 10-team balanced schedule.
SCHEDULE_10 = [
    [(1, 9), (2, 10), (3, 6), (4, 8), (5, 7)],
    [(1, 5), (2, 8),  (3, 7), (4, 10), (6, 9)],
    [(1, 7), (2, 5),  (3, 10), (4, 6), (8, 9)],
    [(1, 4), (2, 3),  (5, 6), (7, 9),  (8, 10)],
    [(1, 3), (2, 4),  (5, 8), (6, 7),  (9, 10)],
    [(1, 2), (3, 4),  (5, 9), (6, 8),  (7, 10)],
]

# 11 teams — 6 rounds, one seed byes each round (the seed absent from the round).
# Balanced like SCHEDULE_10: no repeat pairings, top-4 never meet before R4,
# 1v2 closes; byes fall on the rested top seeds (standings use win %, so unequal
# game counts don't skew seeding). The byes are 3,9,1,2,5,4 across R1..R6.
SCHEDULE_11 = [
    [(10, 7), (6, 2),  (4, 8),  (1, 9),  (5, 11)],
    [(10, 4), (1, 6),  (5, 3),  (11, 7), (8, 2)],
    [(10, 9), (8, 11), (2, 5),  (7, 4),  (3, 6)],
    [(10, 1), (5, 4),  (11, 6), (9, 3),  (8, 7)],
    [(10, 6), (4, 3),  (1, 7),  (11, 2), (9, 8)],
    [(10, 3), (6, 7),  (1, 2),  (5, 8),  (11, 9)],
]

# 12 teams — 6 rounds, 6 matches, everyone plays six. Same balance constraints.
SCHEDULE_12 = [
    [(2, 7),  (4, 12), (9, 8),   (11, 3), (6, 10), (1, 5)],
    [(2, 5),  (10, 1), (3, 6),   (8, 11), (12, 9), (7, 4)],
    [(2, 9),  (11, 4), (6, 7),   (1, 12), (5, 8),  (10, 3)],
    [(2, 11), (6, 9),  (1, 4),   (5, 7),  (10, 12),(3, 8)],
    [(2, 4),  (9, 7),  (11, 12), (6, 8),  (1, 3),  (5, 10)],
    [(2, 1),  (5, 6),  (10, 11), (3, 9),  (8, 4),  (12, 7)],
]

# 14 teams — generated_schedule(14) frozen, so a change to the generator cannot move it.
SCHEDULE_14 = [
    [(1, 11), (2, 8), (3, 10), (4, 13), (5, 12), (6, 7), (9, 14)],
    [(1, 9), (2, 12), (3, 8), (4, 7), (5, 13), (6, 14), (10, 11)],
    [(1, 14), (2, 6), (3, 9), (4, 12), (5, 11), (7, 10), (8, 13)],
    [(1, 3), (2, 10), (4, 5), (6, 13), (7, 9), (8, 12), (11, 14)],
    [(1, 5), (2, 4), (3, 6), (7, 8), (9, 11), (10, 14), (12, 13)],
    [(1, 2), (3, 14), (4, 6), (5, 8), (7, 11), (9, 13), (10, 12)],
]

SCHEDULES = {10: SCHEDULE_10, 11: SCHEDULE_11, 12: SCHEDULE_12, 14: SCHEDULE_14}


def planned_rounds() -> int:
    """The rounds the running edition's format asks for, before the field caps it."""
    return event_format.for_edition().group_rounds or GROUP_ROUNDS


def group_rounds(n: int, rounds: int | None = None) -> int:
    """Rounds the group stage runs: the edition's count (six unless its format
    says otherwise), or a full round-robin if that is shorter."""
    want = planned_rounds() if rounds is None else rounds
    return min(want, n - 1 if n % 2 == 0 else n)


def _circle(order: list[int]) -> list[list[tuple[int, int]]]:
    """Circle-method round-robin over `order` (even length; 0 is the bye)."""
    fixed, rot = order[0], order[1:]
    rounds = []
    for _ in range(len(order) - 1):
        line = [fixed] + rot
        rounds.append([tuple(sorted((line[i], line[-1 - i]))) for i in range(len(line) // 2)])
        rot = rot[-1:] + rot[:-1]
    return rounds


def _top4_clashes(rnd) -> int:
    return sum(1 for a, b in rnd if a <= 4 and b <= 4)


def opponent_spread(rounds, n: int) -> float:
    """Variance of each seed's MEAN opponent seed; the mean keeps byes from counting."""
    tot, games = [0] * (n + 1), [0] * (n + 1)
    for rnd in rounds:
        for a, b in rnd:
            tot[a] += b; tot[b] += a
            games[a] += 1; games[b] += 1
    means = [tot[s] / games[s] for s in range(1, n + 1) if games[s]]
    mu = sum(means) / len(means)
    return sum((m - mu) ** 2 for m in means) / len(means)


def generated_schedule(n: int, trials: int = 150, rounds: int | None = None) -> list[list[tuple[int, int]]]:
    """A balanced group draw for any field, taken as a subset of round-robin rounds.

    Rounds of one round-robin never repeat a pair, and an odd field byes each team
    at most once. Hard rules first (1v2 closes; top-4 clashes out of rounds 1-3),
    then the most even mean-opponent seed. Seeded by n, so a draw never moves."""
    if not MIN_TEAMS <= n <= MAX_TEAMS:
        raise ValueError(f"The group stage supports {MIN_TEAMS}–{MAX_TEAMS} teams.")
    return _generated_schedule(n, trials, group_rounds(n, rounds))


@lru_cache(maxsize=None)
def _generated_schedule(n: int, trials: int, want: int) -> list[list[tuple[int, int]]]:
    rng = random.Random(n)
    best = None
    for _ in range(trials):
        order = list(range(1, n + 1)) + ([0] if n % 2 else [])
        rng.shuffle(order)
        full = [[p for p in rnd if 0 not in p] for rnd in _circle(order)]
        closer = next(i for i, r in enumerate(full) if (1, 2) in r)
        rest = [i for i in range(len(full)) if i != closer]

        def score(pick):
            rounds = sorted((full[i] for i in pick), key=_top4_clashes) + [full[closer]]
            early = sum(_top4_clashes(r) for r in rounds[:3])
            return (early, opponent_spread(rounds, n)), rounds

        pick = rng.sample(rest, want - 1)
        cur, rounds = score(pick)
        improved = True
        while improved:
            improved = False
            for slot in range(len(pick)):
                for cand in rest:
                    if cand in pick:
                        continue
                    trial = pick[:slot] + [cand] + pick[slot + 1:]
                    sc, rs = score(trial)
                    if sc < cur:
                        cur, rounds, pick, improved = sc, rs, trial, True
        if best is None or cur < best[0]:
            best = (cur, rounds)
    return [sorted(rnd) for rnd in best[1]]


generated_schedule.cache_clear = _generated_schedule.cache_clear


def fixed_schedules(rounds: int) -> dict:
    """The hand-kept tables for a group stage of this many rounds, by field size."""
    return SCHEDULES if rounds == GROUP_ROUNDS else SCHEDULES_BY_ROUNDS.get(rounds, {})


def schedule_for(n: int) -> list:
    """The seed-pairing schedule for an n-team field: a fixed table where one is
    kept for the field and its round count, else the generator's draw."""
    fixed = fixed_schedules(group_rounds(n))
    return fixed[n] if n in fixed else generated_schedule(n)


def field_ok(n: int) -> bool:
    return MIN_TEAMS <= n <= MAX_TEAMS


def team_count(scheduled: bool = True) -> int:
    """Number of teams in the field (drives which group schedule is active).
    scheduled=False counts the teams a new draw would take."""
    from . import db
    cond, params = event_field.where() if scheduled else event_field.seedable()
    try:
        return db.query_one(f"SELECT COUNT(*) AS c FROM lan_teams WHERE {cond}", params)["c"] or 0
    except Exception:
        return 0


def active_schedule(n: int | None = None) -> list:
    """The seed-pairing schedule for the current team count. A field with
    searched alternatives (DRAW_OPTIONS) honors the staff-selected draw
    (locked/balanced/fairest); every other supported count has a single draw.
    Falls back to the 10-team layout for preview outside the supported range."""
    n = team_count() if n is None else n
    options = draw_options(n)
    if options:
        return options[active_draw_key(n)]
    return schedule_for(n) if field_ok(n) else SCHEDULE_10

# Saturday timetable — (time, label, kind). kind: 'setup' | 'round' | 'break'.
# SINGLE SOURCE OF TRUTH for Saturday times: round_times() (below), the schedule
# page, the generated-matches view, the team pages, and the .ics feed ALL pull
# from here — edit the times ONLY here and every surface updates at once.
# ⚠ Keep 'round' rows in "H:MM AM/PM – H:MM AM/PM" form: ics.py parses those via
# strptime("%I:%M %p"). 'setup'/'break' rows are display-only (any text is fine).
SATURDAY_TIMETABLE = [
    ("12:30 PM – 1:00 PM", "Player Check In / Setup", "setup"),
    ("1:00 PM – 2:00 PM", "Round 1", "round"),
    ("2:00 PM – 3:00 PM",  "Round 2", "round"),
    ("3:00 PM – 4:00 PM",   "Round 3", "round"),
    ("4:00 PM – 6:00 PM",   "Food Break", "break"),
    ("6:00 PM – 7:00 PM",   "Round 4", "round"),
    ("7:00 PM – 8:00 PM",   "Round 5", "round"),
    ("8:00 PM – 9:00 PM",   "Round 6", "round"),
]


def seed_map(scheduled: bool = True) -> dict[int, dict]:
    """seed number -> team row, for teams in the field that have a seed assigned.

    Resilient: returns {} if the DB is unreachable so the template still renders."""
    from . import db
    cond, params = event_field.where() if scheduled else event_field.seedable()
    try:
        rows = db.query_all(f"SELECT id, name, tag, seed FROM lan_teams WHERE seed IS NOT NULL AND {cond}",
                            params)
    except Exception:
        return {}
    return {r["seed"]: r for r in rows}


def rounds_with_teams():
    """Schedule with team rows overlaid where seeds are assigned.

    Each match: {a_seed, b_seed, a_team, b_team} (team None if seed unfilled)."""
    smap = seed_map()
    return [
        [
            {"a_seed": a, "b_seed": b, "a_team": smap.get(a), "b_team": smap.get(b)}
            for (a, b) in rnd
        ]
        for rnd in active_schedule()
    ]


def seeds_locked() -> bool:
    n = team_count()
    return field_ok(n) and len(seed_map()) >= n


# Alternative group draws surfaced for staff to weigh against the locked table.
# The ten- and twelve-team ones came out of an exact search over every legal draw;
# all obey the same rules (no rematch, no top-four before Round 4, 1v2 last). They
# are NOT in SCHEDULES, and only used once staff (or a field's default) set one active.
SCHEDULE_10_BALANCED = [  # variance 5.80 — keeps all six top-4 clashes + the 1v2 finale
    [(1, 9), (2, 7), (3, 10), (4, 5), (6, 8)],
    [(1, 5), (2, 10), (3, 6), (4, 9), (7, 8)],
    [(1, 8), (2, 6), (3, 7), (4, 10), (5, 9)],
    [(1, 4), (2, 3), (5, 8), (6, 7), (9, 10)],
    [(1, 3), (2, 4), (5, 7), (6, 9), (8, 10)],
    [(1, 2), (3, 4), (5, 6), (7, 10), (8, 9)],
]
SCHEDULE_10_FAIREST = [  # variance 1.20 — statistical floor; drops the 1v2 and 3v4 games
    [(1, 6), (2, 5), (3, 7), (4, 9), (8, 10)],
    [(1, 5), (2, 8), (3, 10), (4, 7), (6, 9)],
    [(1, 8), (2, 9), (3, 6), (4, 10), (5, 7)],
    [(1, 4), (2, 3), (5, 10), (6, 8), (7, 9)],
    [(1, 7), (2, 4), (3, 8), (5, 9), (6, 10)],
    [(1, 3), (2, 6), (4, 5), (7, 10), (8, 9)],
]
SCHEDULE_12_BALANCED = [  # variance 5.83 — the most even draw that keeps all six top-4 clashes
    [(1, 5), (2, 8), (3, 11), (4, 12), (6, 9), (7, 10)],
    [(1, 10), (2, 9), (3, 12), (4, 11), (5, 6), (7, 8)],
    [(1, 12), (2, 11), (3, 6), (4, 7), (5, 10), (8, 9)],
    [(1, 3), (2, 4), (5, 7), (6, 8), (9, 12), (10, 11)],
    [(1, 4), (2, 3), (5, 8), (6, 10), (7, 9), (11, 12)],
    [(1, 2), (3, 4), (5, 9), (6, 7), (8, 11), (10, 12)],
]
SCHEDULE_12_FAIREST = [  # variance 0 — every slate 39; keeps 1v2, 3v4, 1v3, 2v4
    [(1, 5), (2, 8), (3, 7), (4, 6), (9, 10), (11, 12)],
    [(1, 6), (2, 5), (3, 8), (4, 7), (9, 11), (10, 12)],
    [(1, 11), (2, 12), (3, 9), (4, 10), (5, 7), (6, 8)],
    [(1, 3), (2, 4), (5, 10), (6, 9), (7, 12), (8, 11)],
    [(1, 12), (2, 9), (3, 10), (4, 11), (5, 8), (6, 7)],
    [(1, 2), (3, 4), (5, 11), (6, 10), (7, 9), (8, 12)],
]
# Fourteen teams: no draw gives every slate the same sum (parity). The balanced
# draw came out of a heuristic search, so it is the best found, not a proven
# best; the fairest is the proven floor (one slate each at 44 and 46).
SCHEDULE_14_BALANCED = [  # variance 6.29 — keeps all six top-4 clashes, 1v2 closes
    [(1, 5), (2, 12), (3, 13), (4, 14), (6, 7), (8, 10), (9, 11)],
    [(1, 13), (2, 14), (3, 10), (4, 11), (5, 7), (6, 9), (8, 12)],
    [(1, 14), (2, 8), (3, 12), (4, 13), (5, 9), (6, 10), (7, 11)],
    [(1, 3), (2, 4), (5, 11), (6, 8), (7, 9), (10, 13), (12, 14)],
    [(1, 4), (2, 3), (5, 12), (6, 11), (7, 10), (8, 9), (13, 14)],
    [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10), (11, 14), (12, 13)],
]
SCHEDULE_14_FAIREST = [  # variance 2/14 — slates 44-46; keeps 1v2, 3v4, 1v3, 2v4
    [(1, 5), (2, 6), (3, 7), (4, 8), (9, 10), (11, 13), (12, 14)],
    [(1, 8), (2, 13), (3, 11), (4, 12), (5, 9), (6, 7), (10, 14)],
    [(1, 13), (2, 7), (3, 10), (4, 9), (5, 11), (6, 12), (8, 14)],
    [(1, 3), (2, 14), (4, 11), (5, 8), (6, 10), (7, 12), (9, 13)],
    [(1, 14), (2, 4), (3, 12), (5, 10), (6, 9), (7, 13), (8, 11)],
    [(1, 2), (3, 4), (5, 6), (7, 9), (8, 10), (11, 12), (13, 14)],
]

# Seven rounds, fourteen teams: every team plays all seven maps of the pool.
# generated_schedule(14, rounds=7) frozen, so a change to the generator cannot move it.
SCHEDULE_14_R7 = [
    [(1, 11), (2, 14), (3, 5), (4, 7), (6, 10), (8, 12), (9, 13)],
    [(1, 7), (2, 13), (3, 10), (4, 8), (5, 9), (6, 11), (12, 14)],
    [(1, 6), (2, 7), (3, 13), (4, 10), (5, 14), (8, 9), (11, 12)],
    [(1, 3), (2, 11), (4, 6), (5, 8), (7, 9), (10, 12), (13, 14)],
    [(1, 9), (2, 4), (3, 12), (5, 6), (7, 8), (10, 13), (11, 14)],
    [(1, 13), (2, 3), (4, 5), (6, 14), (7, 11), (8, 10), (9, 12)],
    [(1, 2), (3, 8), (4, 12), (5, 10), (6, 9), (7, 14), (11, 13)],
]
# Slates 52-53, variance 0.25: the arithmetic floor (the mean is not whole). Keeps
# 1v2, 3v4, 1v3, 2v4.
SCHEDULE_14_R7_FAIREST = [
    [(1, 7), (2, 6), (3, 9), (4, 5), (8, 14), (10, 13), (11, 12)],
    [(1, 9), (2, 10), (3, 11), (4, 12), (5, 8), (6, 14), (7, 13)],
    [(1, 11), (2, 13), (3, 5), (4, 10), (6, 8), (7, 12), (9, 14)],
    [(1, 3), (2, 4), (5, 9), (6, 7), (8, 13), (10, 12), (11, 14)],
    [(1, 8), (2, 11), (3, 4), (5, 6), (7, 10), (9, 13), (12, 14)],
    [(1, 12), (2, 7), (3, 14), (4, 6), (5, 13), (8, 11), (9, 10)],
    [(1, 2), (3, 8), (4, 14), (5, 10), (6, 12), (7, 9), (11, 13)],
]
# Slates 50-54: every top-four game, the best a search found (not proven).
SCHEDULE_14_R7_BALANCED = [
    [(1, 10), (2, 13), (3, 14), (4, 12), (5, 7), (6, 11), (8, 9)],
    [(1, 11), (2, 14), (3, 13), (4, 6), (5, 10), (7, 9), (8, 12)],
    [(1, 12), (2, 5), (3, 9), (4, 14), (6, 7), (8, 13), (10, 11)],
    [(1, 3), (2, 12), (4, 13), (5, 8), (6, 9), (7, 11), (10, 14)],
    [(1, 4), (2, 3), (5, 9), (6, 8), (7, 10), (11, 12), (13, 14)],
    [(1, 8), (2, 4), (3, 7), (5, 6), (9, 10), (11, 13), (12, 14)],
    [(1, 2), (3, 4), (5, 11), (6, 10), (7, 8), (9, 14), (12, 13)],
]
SCHEDULES_BY_ROUNDS = {7: {14: SCHEDULE_14_R7}}

# Staff-selectable 10-team draws. materialize_matches() + the schedule preview
# both resolve through active_draw_key(); anything but these keys means the field's default.
DRAW_CHOICES = {"locked": SCHEDULE_10, "balanced": SCHEDULE_10_BALANCED, "fairest": SCHEDULE_10_FAIREST}
# Every six-round field size that has searched alternatives, keyed the same way.
DRAW_OPTIONS = {
    10: DRAW_CHOICES,
    12: {"locked": SCHEDULE_12, "balanced": SCHEDULE_12_BALANCED, "fairest": SCHEDULE_12_FAIREST},
    14: {"locked": SCHEDULE_14, "balanced": SCHEDULE_14_BALANCED, "fairest": SCHEDULE_14_FAIREST},
}
# The same for any other round count.
DRAW_OPTIONS_BY_ROUNDS = {
    7: {14: {"locked": SCHEDULE_14_R7, "balanced": SCHEDULE_14_R7_BALANCED,
             "fairest": SCHEDULE_14_R7_FAIREST}},
}
# By (field, rounds). Where a field has no hand-verified table, its frozen
# generated draw is the weakest of the three, so another one is the default.
DEFAULT_DRAW = {(14, 6): "fairest", (14, 7): "fairest"}
DRAW_TITLES = {"locked": "Locked draw", "balanced": "Balanced draw", "fairest": "Fairest draw"}
FIELD_DRAW_TITLES = {14: {"locked": "Generated draw"}}
# How the public essay may describe each draw: 'exhaustive' (an exact search
# over every legal draw stands behind it, or it sits on a proven floor),
# 'searched' (best a search found) or 'generated' (the scheduler's own draw).
DRAW_PROVENANCE = {
    (14, 6): {"locked": "generated", "balanced": "searched", "fairest": "exhaustive"},
    (14, 7): {"locked": "generated", "balanced": "searched", "fairest": "exhaustive"},
}
TOP4_PAIRS = ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4))


def draw_options(n: int) -> dict | None:
    """The selectable draws for an n-team field at the edition's round count, or None."""
    rounds = group_rounds(n)
    table = DRAW_OPTIONS if rounds == GROUP_ROUNDS else DRAW_OPTIONS_BY_ROUNDS.get(rounds, {})
    return table.get(n)


def default_draw(n: int) -> str:
    return DEFAULT_DRAW.get((n, group_rounds(n)), "locked")


def draw_title(n: int, key: str) -> str:
    return FIELD_DRAW_TITLES.get(n, {}).get(key, DRAW_TITLES[key])


def draw_setting(n: int) -> str:
    """The lan_settings name holding the staff pick for an n-team field. Ten and
    twelve keep the one shared name they always had; any other field has its own,
    so a pick made while the field stood at twelve does not carry to fourteen.
    A round count other than six has its own name too, since its draws differ."""
    rounds = group_rounds(n)
    if rounds != GROUP_ROUNDS:
        return f"active_draw_{n}_r{rounds}"
    return "active_draw" if n in (10, 12) else f"active_draw_{n}"


def active_draw_key(n: int) -> str:
    """Which draw staff have set active for an n-team field, else its default."""
    from . import seeding
    k = seeding.get_setting(draw_setting(n))
    return k if k in DRAW_CHOICES else default_draw(n)


def draw_provenance(n: int, key: str) -> str:
    if not draw_options(n):
        return "generated"
    return DRAW_PROVENANCE.get((n, group_rounds(n)), {}).get(key, "exhaustive")


def sos_field(n: int) -> bool:
    """Whether strength of schedule compares across this field: every team plays
    the same number of games (an even field) and the draw is a real choice
    (not a full round-robin, where every slate is fixed)."""
    return field_ok(n) and n % 2 == 0 and group_rounds(n) < n - 1


def draw_count(n: int) -> int:
    """Ways to give every seed of an even field group_rounds(n) opponents with no rematch: the
    labelled regular graphs of that degree on n seeds, counted exactly. Ignores
    the round order, which never changes a slate."""
    return _draw_count(n, group_rounds(n))


# Keyed on the round count too: staff can change it while the app runs.
@lru_cache(maxsize=None)
def _draw_count(n: int, k: int) -> int:

    @lru_cache(maxsize=None)
    def go(need: tuple[int, ...]) -> int:
        # need[d] = seeds not yet placed that still want d more opponents.
        d = next((i for i, c in enumerate(need) if c), None)
        if d is None:
            return 1
        rest = list(need)
        rest[d] -= 1
        if d == 0:
            return go(tuple(rest))
        total = 0

        def pick(cls, left, cur, ways):
            nonlocal total
            if left == 0:
                total += ways * go(tuple(cur))
                return
            if cls > k:
                return
            for t in range(min(rest[cls], left) + 1):
                nxt = cur[:]
                nxt[cls] -= t
                nxt[cls - 1] += t
                pick(cls + 1, left - t, nxt, ways * comb(rest[cls], t))

        pick(1, d, rest, 1)
        return total

    return go(tuple([0] * k + [n]))


def _draw_stats(rounds, n: int | None = None):
    """SoS spread + marquee facts for one seed-pairing draw of an even field."""
    n = n or max(x for rnd in rounds for p in rnd for x in p)
    opp = {s: [] for s in range(1, n + 1)}
    for rnd in rounds:
        for a, b in rnd:
            opp[a].append(b); opp[b].append(a)
    sos = {s: sum(opp[s]) for s in range(1, n + 1)}
    mean = sum(sos.values()) / n
    return {
        "variance": sum((v - mean) ** 2 for v in sos.values()) / n,
        "min": min(sos.values()), "max": max(sos.values()),
        "top4_clashes": sum(1 for a, b in TOP4_PAIRS if b in opp[a]),
        "top4_missing": [f"{a} v {b}" for a, b in TOP4_PAIRS if b not in opp[a]],
        "has_1v2": 2 in opp[1],
    }


def even_slates_possible(n: int) -> bool | None:
    """Whether some draw gives every seed an identical slate; None if not worked out.

    Impossible when the mean slate is odd and there is an odd number of odd seeds:
    every seed would need an odd count of odd opponents, and summed over the odd
    seeds that count is twice the odd-v-odd games, so even. Possible where a
    searched draw for the field already achieves it."""
    k = group_rounds(n)
    if (k * (n + 1)) % 2:
        return False
    if (k * (n + 1) // 2) % 2 and ((n + 1) // 2) % 2:
        return False
    if any(_draw_stats(r, n)["variance"] == 0 for r in (draw_options(n) or {}).values()):
        return True
    return None


_LEADS_14 = {
    "locked": "What the scheduler draws on its own, kept for comparison.",
    "balanced": "The most even draw a search found that keeps every top-four game "
                "(the best found, not proven the best).",
    "fairest": "The most even draw there is (proven).",
}
FIELD_DRAW_LEADS = {(14, 6): _LEADS_14, (14, 7): _LEADS_14}


def _draw_note(key: str, st: dict, n: int | None = None) -> str:
    leads = FIELD_DRAW_LEADS.get((n, group_rounds(n)) if n else None, {})
    lead = leads.get(key) or {
        "locked": "The default.",
        "balanced": "The most even draw that keeps every top-four game.",
        "fairest": "The most even draw there is."}[key]
    if key in leads and key == default_draw(n):
        lead = f"The default. {lead}"
    if st["max"] == st["min"]:
        spread = f"Every team's slate is exactly {st['min']}."
    else:
        spread = f"Slates run {st['min']} to {st['max']}."
    if not st["top4_missing"]:
        marquee = "All six top-four games are played"
    else:
        marquee = f"{', '.join(st['top4_missing'])} never happen{'s' if len(st['top4_missing']) == 1 else ''}"
    finale = ", with 1 v 2 in the last round." if st["has_1v2"] else ", and 1 v 2 is not played."
    return f"{lead} {spread} {marquee}{finale}"


def schedule_options():
    """The locked draw plus the two searched alternatives, teams overlaid, for
    the staff schedule-decision panel. None unless the field has alternatives
    (DRAW_OPTIONS) and its seeds are locked."""
    n = team_count()
    choices = draw_options(n)
    if not choices:
        return None
    smap = seed_map()
    if len(smap) < n:
        return None
    times = round_times()
    active = active_draw_key(n)
    default = default_draw(n)
    out = []
    for key, rounds in choices.items():
        stats = _draw_stats(rounds, n)
        out.append({
            "key": key, "title": draw_title(n, key), "current": key == active,
            "default": key == default, "default_title": draw_title(n, default),
            "note": _draw_note(key, stats, n), "stats": stats, "n": n, "draws": draw_count(n),
            "rounds": [
                {"n": i, "time": times.get(i), "matches": [
                    {"a": smap[a], "b": smap[b], "top4": a < 5 and b < 5}
                    for a, b in rnd]}
                for i, rnd in enumerate(rounds, 1)
            ],
        })
    return out


def _sos_domain(n: int = 10):
    """The true SoS scale: hardest possible slate (the k lowest other seeds) to
    easiest (the k highest), k being the games each team plays.

    The bar chart anchors to THIS, not to the observed min/max. Min-max normalising
    pins the toughest slate at 100% and the easiest at 0% however tight the real
    band is — so a tight spread renders as a full-width chasm, and would do so even
    for a perfectly even draw. Anchoring to the real scale lets the bars show what's
    actually true: everyone lands near the mean.
    """
    k = group_rounds(n)
    lo, hi = [], []
    for s in range(1, n + 1):
        others = [x for x in range(1, n + 1) if x != s]
        lo.append(sum(others[:k]))
        hi.append(sum(others[-k:]))
    return min(lo), max(hi)


def strength_of_schedule():
    """Per-seed strength of schedule for the group draw, teams overlaid.

    SoS = the sum of a seed's opponents' seed numbers (lower = a tougher slate).
    Returns None unless every seed of a field sos_field() accepts is locked.
    Cheap: arithmetic over the pairing table, plus a cached count of draws."""
    n = team_count()
    if not sos_field(n):
        return None
    smap = seed_map()
    if len(smap) < n:
        return None
    rounds = active_schedule(n)
    opp = {s: [] for s in range(1, n + 1)}
    for rnd in rounds:
        for a, b in rnd:
            opp[a].append(b); opp[b].append(a)
    rows = [{"seed": s, "team": smap[s], "opponents": sorted(opp[s]), "sos": sum(opp[s])}
            for s in range(1, n + 1)]
    vals = [r["sos"] for r in rows]
    mean = sum(vals) / len(vals)
    dom_min, dom_max = _sos_domain(n)
    stats = _draw_stats(rounds, n)
    options = draw_options(n) or {}
    return {
        "rows": rows,
        "n": n,
        "games": group_rounds(n),
        "draws": draw_count(n),
        "mean": mean,
        "variance": sum((v - mean) ** 2 for v in vals) / len(vals),
        "min": min(vals), "max": max(vals),
        # True scale for the bars — see _sos_domain.
        "dom_min": dom_min, "dom_max": dom_max,
        # Marquee facts about the ACTIVE draw, so the published assessment can be
        # stated from this draw's own numbers instead of by comparison with the
        # alternatives (which are staff-only and must never be published).
        "top4_clashes": stats["top4_clashes"],
        "has_1v2": stats["has_1v2"],
        "top4_missing": stats["top4_missing"],
        "active_draw": active_draw_key(n) if options else "locked",
        "provenance": draw_provenance(n, active_draw_key(n) if options else "locked"),
        # Field facts, not comparisons: whether an identical slate for all is
        # reachable, and whether keeping every top-four game rules it out.
        "even_possible": even_slates_possible(n),
        "searched": bool(options),
        "even_costs_top4": bool(options) and _draw_stats(options["balanced"], n)["variance"] > 0,
    }


# ── materialized matches (after seeds lock) ──────────────────────────────
def get_matches(ed: str | None = None) -> list[dict]:
    """One edition's lan_schedule rows (the running one unless named) joined
    with team names, ordered by round. [] if none/down."""
    from . import db
    try:
        return db.query_all(
            """
            SELECT m.id, m.round, m.station, m.`map` AS map, m.status,
                   m.team_a_id, m.team_b_id, m.score_a, m.score_b, m.winner_team_id,
                   ta.name AS a_name, ta.tag AS a_tag, ta.seed AS a_seed,
                   tb.name AS b_name, tb.tag AS b_tag, tb.seed AS b_seed
            FROM lan_schedule m
            JOIN lan_teams ta ON ta.id = m.team_a_id
            JOIN lan_teams tb ON tb.id = m.team_b_id
            WHERE m.edition = %s
            ORDER BY m.round, m.id
            """, (ed or edition(),)
        )
    except Exception:
        return []


def matches_exist() -> bool:
    return len(get_matches()) > 0


def materialize_matches(staff_request=None):
    """Insert lan_schedule rows from the active schedule, mapping seed->team.
    Requires a supported field with every seed assigned (byes create no row).
    A new draw takes public teams only, so regenerating is how staff drop a
    team that went back to pending after the last one."""
    from . import admin_audit, db
    n = team_count(scheduled=False)
    if not field_ok(n):
        raise ValueError(f"The group stage supports {MIN_TEAMS}–{MAX_TEAMS} teams — adjust the field first.")
    smap = seed_map(scheduled=False)
    if set(smap) != set(range(1, n + 1)):
        raise ValueError("Seeds are not locked — cannot generate matches.")
    # Regenerating replaces this edition's draw. Refuse once any of its matches
    # carries a reported result, so a late draw change can't silently erase
    # played games. Other editions' rows are never read or touched here.
    ed = edition()
    played = db.query_one(
        "SELECT COUNT(*) AS c FROM lan_schedule WHERE edition=%s AND (status='final' "
        "OR score_a IS NOT NULL OR score_b IS NOT NULL OR winner_team_id IS NOT NULL)", (ed,))
    if played and played["c"]:
        raise ValueError(
            "Matches already have reported results — regenerating would erase them. "
            "Clear the results first if you truly mean to rebuild the schedule.")
    schedule = active_schedule(n)
    stmts = [("DELETE FROM lan_schedule WHERE edition=%s", (ed,))]
    for rnd_i, rnd in enumerate(schedule, 1):
        for a, b in rnd:
            stmts.append((
                "INSERT INTO lan_schedule (edition, round, team_a_id, team_b_id, status) "
                "VALUES (%s, %s, %s, %s, 'pending')",
                (ed, rnd_i, smap[a]["id"], smap[b]["id"]),
            ))
    if staff_request is not None:
        draw = f", draw {active_draw_key(n)}" if draw_options(n) else ""
        stmts.append(admin_audit.stmt_request(staff_request, "schedule_generate", "schedule",
                                              None, f"{n} teams{draw}"))
    db.execute_all(stmts)


class ResultsLocked(ValueError):
    """Group results feed the bracket's seeding, so once it is drawn only staff edit them."""


# Held in the write itself, so a report racing the bracket draw cannot land after it.
UNLOCKED = "NOT EXISTS (SELECT 1 FROM lan_bracket WHERE edition=%s)"
TIE = ("A group match cannot end level: play overtime to a winner (ruleset §1.10) "
       "and report the final score.")
LOCKED = ("Group results are locked now the bracket is drawn. Ask staff to "
          "correct a result.")


def results_locked() -> bool:
    """Whether the running edition's bracket is drawn."""
    from . import db
    return db.query_one("SELECT 1 AS x FROM lan_bracket WHERE edition=%s LIMIT 1",
                        (edition(),)) is not None


def report_result(match_id: int, score_a: int, score_b: int, reporter_discord_id: int | None,
                  staff_request=None):
    """A captain's report, or staff's when `staff_request` is the signed-in
    staff request. Staff may edit after the bracket is drawn, and that edit is
    logged as a staff action beside the result log."""
    from . import admin_audit, audit, db
    if score_a == score_b:
        raise ValueError(TIE)
    ed = edition()
    m = db.query_one(
        "SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status "
        "FROM lan_schedule WHERE id=%s AND edition=%s", (match_id, ed)
    )
    if not m:
        raise ValueError("No such match.")
    locked = results_locked()
    if locked and staff_request is None:
        raise ResultsLocked(LOCKED)
    guard, guard_params = ("", ()) if staff_request is not None else (UNLOCKED, (ed,))
    winner = m["team_a_id"] if score_a > score_b else m["team_b_id"]
    stmts = [
        ("UPDATE lan_schedule SET score_a=%s, score_b=%s, winner_team_id=%s, status='final', "
         "reported_by=%s, reported_at=NOW() WHERE id=%s AND edition=%s"
         + (f" AND {guard}" if guard else ""),
         (score_a, score_b, winner, reporter_discord_id, match_id, ed, *guard_params)),
        audit.stmt("schedule", match_id, "edit" if m["status"] == "final" else "report",
                   {"a": m["score_a"], "b": m["score_b"], "winner": m["winner_team_id"],
                    "status": m["status"]},
                   {"a": score_a, "b": score_b, "winner": winner, "status": "final"},
                   reporter_discord_id, where=guard, where_params=guard_params),
    ]
    if locked:
        before = "pending" if m["score_a"] is None else f"{m['score_a']}-{m['score_b']}"
        stmts.append(admin_audit.stmt_request(staff_request, "schedule_result_after_bracket",
                                              f"match:{match_id}", before,
                                              f"{score_a}-{score_b}"))
    db.execute_all(stmts)


def record_forfeit(match_id: int, winner_side: str, kind: str, staff_request):
    """Staff: this match was not played and `winner_side` ('a' or 'b') takes it.
    A win with no score, so no differential moves. Allowed after the bracket is
    drawn, like any staff correction, and logged in both logs."""
    from . import admin_audit, audit, db, forfeits
    if kind not in forfeits.KINDS:
        raise ValueError("Forfeit or no-show?")
    ed = edition()
    m = db.query_one(
        "SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status "
        "FROM lan_schedule WHERE id=%s AND edition=%s", (match_id, ed))
    if not m:
        raise ValueError("No such match.")
    winner = forfeits.winner_of(m, winner_side)
    actor = staff_request.session.get("discord_id")
    before = ("pending" if m["status"] != "final" else
              "forfeit" if m["score_a"] is None else f"{m['score_a']}-{m['score_b']}")
    db.execute_all([
        ("UPDATE lan_schedule SET score_a=NULL, score_b=NULL, winner_team_id=%s, status='final', "
         "reported_by=%s, reported_at=NOW() WHERE id=%s AND edition=%s",
         (winner, actor, match_id, ed)),
        audit.stmt("schedule", match_id, kind,
                   {"a": m["score_a"], "b": m["score_b"], "winner": m["winner_team_id"],
                    "status": m["status"]},
                   {"a": None, "b": None, "winner": winner, "status": "final"}, actor),
        admin_audit.stmt_request(staff_request, "result_forfeit", f"match:{match_id}", before,
                                 f"{kind}: team {winner} wins"),
    ])


def match_slots(rounds, capacity: int) -> dict[tuple[int, int, int], int]:
    """(round, seed_a, seed_b) -> time slot. A round bigger than the venue spills
    into the next slot, and no team plays a later round before an earlier one."""
    pending = [(ri, a, b) for ri, rnd in enumerate(rounds, 1) for a, b in rnd]
    out, slot = {}, 0
    while pending:
        slot += 1
        busy, used, left = set(), 0, []
        for m in pending:
            _, a, b = m
            if used < capacity and a not in busy and b not in busy:
                out[m] = slot
                used += 1
            else:
                left.append(m)
            busy.update((a, b))
        pending = left
    return out


def slot_plan(n: int | None = None) -> dict[tuple[int, int, int], int]:
    """match_slots() for a field of n, or for the live field and draw when n is None.
    The live field is held to the edition's servers; a field of n is a what-if,
    sized by the edition's seat total alone."""
    from . import stations
    if n is None:
        return match_slots(active_schedule(), stations.capacity())
    rounds = schedule_for(n) if field_ok(n) else SCHEDULE_10
    return match_slots(rounds, stations.seat_capacity())


def _clock(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h % 24 < 12 else 'PM'}"


def _event_days():
    from . import ics
    try:
        return ics.days()
    except Exception:
        return None


def _slot_offsets(plan, days) -> dict[int, int]:
    """Time slot -> days from the group day: a slot plays on the day of the
    earliest round in it. Empty until the edition has dates."""
    if days is None:
        return {}
    earliest: dict[int, int] = {}
    for (rnd, _a, _b), slot in plan.items():
        earliest[slot] = min(earliest.get(slot, rnd), rnd)
    chosen = round_days(days)
    return {slot: (chosen.get(rnd, days.group) - days.group).days for slot, rnd in earliest.items()}


def _format_rows(fmt, days, plan, n: int | None) -> list[tuple]:
    """(day offset, start, end, label, kind, slot) for a format that sets its own clock.
    Each slot plays on the day of the earliest round in it; a day's slots run
    back to back from the format's start for that day."""
    rounds = len({r for r, _a, _b in plan})
    slots = max(plan.values())
    offsets = _slot_offsets(plan, days)
    starts = dict(fmt.day_starts)
    word = "Round" if slots == rounds else "Block"
    rows, cursor = [], {}
    for slot in range(1, slots + 1):
        off = offsets[slot]
        t = cursor.get(off, starts.get(off, starts.get(0, 13 * 60)))
        rows.append((off, t, t + fmt.slot_minutes, f"{word} {slot}", "round", slot))
        cursor[off] = t + fmt.slot_minutes
    for off in sorted(cursor):
        first = min(r[1] for r in rows if r[0] == off)
        rows.append((off, first - 30, first, "Player Check In / Setup", "setup", None))
    rows += [(b.day, b.start, b.end, b.label, b.kind, None) for b in fmt.blocks]
    from . import bracket
    eve = bracket.eve_rows(n)
    if eve:
        opens, ends = min(r[0] for r in eve), cursor.get(0)
        if ends is not None and opens - ends >= 30:
            rows.append((0, ends, opens, fmt.dinner_label, "break", None))
        rows += [(0, a, b, label, "playoff", None) for a, b, label in eve]
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    return rows


def _timetable(n: int | None = None, plan=None) -> list[tuple]:
    """Every group-stage timetable row as (day offset, time, label, kind, slot)."""
    plan = slot_plan(n) if plan is None else plan
    if not plan:
        return []
    days = _event_days()
    fmt = event_format.current(days)
    if fmt.day_starts and days is not None:
        return [(off, f"{_clock(a)} – {_clock(b)}", label, kind, slot)
                for off, a, b, label, kind, slot in _format_rows(fmt, days, plan, n)]
    slot_days = _slot_offsets(plan, days)
    out, k = [], 0
    for time, label, kind in _default_timetable(plan):
        k += kind == "round"
        slot = k if kind == "round" else None
        out.append((slot_days.get(slot, 0), time, label, kind, slot))
    return out


def saturday_timetable(n: int | None = None, plan=None) -> list[tuple[str, str, str]]:
    """The group stage's timetable rows, every day of it, in order. An edition whose
    format sets its own clock gets that; any other runs SATURDAY_TIMETABLE sized to the field."""
    plan = slot_plan(n) if plan is None else plan
    days = _event_days()
    fmt = event_format.current(days)
    if not (fmt.day_starts and days is not None):
        return _default_timetable(plan)
    return [(time, label, kind) for _o, time, label, kind, _s in _timetable(n, plan)]


def _default_timetable(plan) -> list[tuple[str, str, str]]:
    """SATURDAY_TIMETABLE sized to the field: fewer rounds drop rows; more slots
    than rounds (a field bigger than the venue) start earlier and still end at 9 PM."""
    slots = max(plan.values())
    rounds_in_table = sum(1 for _t, _l, kind in SATURDAY_TIMETABLE if kind == "round")
    if slots == rounds_in_table:
        return SATURDAY_TIMETABLE
    if slots < rounds_in_table:
        out, seen = [], 0
        for row in SATURDAY_TIMETABLE:
            if row[2] == "round":
                if seen == slots:
                    break
                seen += 1
            out.append(row)
        while out and out[-1][2] == "break":
            out.pop()
        return out
    start = 21 * 60 - slots * 60 - 120
    before = (slots + 1) // 2
    word = "Round" if slots == len({r for r, _a, _b in plan}) else "Block"
    rows = [(f"{_clock(start - 30)} – {_clock(start)}", "Player Check In / Setup", "setup")]
    t = start
    for k in range(1, slots + 1):
        if k == before + 1:
            rows.append((f"{_clock(t)} – {_clock(t + 120)}", "Food Break", "break"))
            t += 120
        rows.append((f"{_clock(t)} – {_clock(t + 60)}", f"{word} {k}", "round"))
        t += 60
    return rows


def slot_times(n: int | None = None, plan=None) -> dict[int, str]:
    """Time slot number -> its timetable label."""
    return {slot: time for _o, time, _l, kind, slot in _timetable(n, plan) if kind == "round"}


def parse_clock(text) -> int | None:
    """'13:30', '1:30 PM' or '1:30pm' as minutes past midnight; None if it is none of them."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])?\s*", str(text or ""))
    if not m or int(m[2]) > 59:
        return None
    h = int(m[1])
    if m[3]:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if m[3].lower() == "pm" else 0)
    elif h > 23:
        return None
    return h * 60 + int(m[2])


# A start before this hour belongs to the evening before it: nothing is played at dawn.
NIGHT_ENDS = 6 * 60


def night_minutes(label) -> int | None:
    """When a clock or timetable label starts, in minutes from the event day's
    midnight; a start past midnight is over 1440."""
    at = parse_clock(str(label or "").split(" – ")[0])
    return at if at is None or at >= NIGHT_ENDS else at + 24 * 60


def label_span(label: str) -> tuple[int, int] | None:
    """A label as (start, end) in night_minutes(); the end is always after the start."""
    parts = str(label or "").split(" – ")
    if len(parts) != 2:
        return None
    a, b = night_minutes(parts[0]), parse_clock(parts[1])
    if a is None or b is None:
        return None
    while b <= a:
        b += 24 * 60
    return a, b


def played_on(day: _date | None, label) -> _date | None:
    """The calendar date something starts on, given the event day it belongs to:
    the next date when the start is past midnight."""
    at = night_minutes(label) if day is not None else None
    return day if at is None else day + _timedelta(days=at // (24 * 60))


def moved_label(label: str, start: int) -> str:
    """A timetable label moved to start at `start`, keeping its length."""
    sp = label_span(label)
    if sp is None:
        return label
    return f"{_clock(start)} – {_clock(start + sp[1] - sp[0])}"


def round_starts_key(ed: str | None = None) -> str:
    return f"round_starts:{ed or edition()}"


def round_starts() -> dict[int, int]:
    """Staff-set start times, round -> minutes past midnight, for this edition.
    Unreadable reads as none set, so the timetable still renders."""
    from . import seeding
    try:
        raw = json.loads(seeding.get_setting(round_starts_key()) or "{}")
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {int(k): v for k, v in raw.items()
            if str(k).isdigit() and isinstance(v, int) and 0 <= v < 24 * 60}


def round_days_key(ed: str | None = None) -> str:
    return f"round_days:{ed or edition()}"


def _stored_day(value, days) -> _date | None:
    """A staff pick as stored, placed on this edition's days. A pick keeps its
    weekday when the dates move (a Friday round stays on Friday while the event
    has one); failing that its offset from the group day. Stored as
    {"off", "wd"}; older picks are a bare offset or an ISO date."""
    off = wd = None
    if isinstance(value, dict):
        off, wd = value.get("off"), value.get("wd")
    elif isinstance(value, int):
        off = value
    else:
        try:
            picked = _date.fromisoformat(str(value))
        except ValueError:
            return None
        if picked in (*days.before, days.group):
            return picked
        wd = picked.weekday()
        off = (picked - days.group).days
    off = off if isinstance(off, int) and not isinstance(off, bool) else None
    wd = wd if isinstance(wd, int) and not isinstance(wd, bool) and 0 <= wd <= 6 else None
    if wd is not None:
        for d in (*days.before, days.group):
            if d.weekday() == wd:
                return d
    return days.group + _timedelta(days=off) if off is not None else None


def stored_pick(d: _date, days) -> dict:
    """How a pick is kept: its weekday, and its offset for when that day is gone."""
    return {"off": (d - days.group).days, "wd": d.weekday()}


def staff_round_days(days) -> dict[int, _date]:
    """What staff picked per round for this edition, valid or not."""
    from . import seeding
    raw = json.loads(seeding.get_setting(round_days_key()) or "{}")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        d = _stored_day(v, days)
        if str(k).isdigit() and d is not None:
            out[int(k)] = d
    return out


def stranded_round_days(days=None) -> list[int]:
    """Rounds staff put on a day the edition's dates no longer hold. They play
    on the format's day until staff set them again, so the schedule page says so."""
    from . import ics
    try:
        days = ics.days() if days is None else days
        if days is None:
            return []
        picks = staff_round_days(days)
    except Exception:
        return []
    event = {*days.before, days.group}
    return sorted(r for r, d in picks.items() if d not in event)


def default_round_days(days) -> dict[int, _date]:
    """The edition format's day for each round it puts off the group day."""
    fmt = event_format.current(days)
    return {r: days.group + _timedelta(days=off) for r, off in fmt.round_days}


def round_days(days=None) -> dict[int, _date]:
    """The match day of every group round not on the group day, for this edition:
    the format's day, unless staff picked another. A day that is no longer one of
    the event's days reads as unset, so moving the edition's dates cannot strand
    a round; a pick kept as an offset moves with the dates."""
    from . import ics
    try:
        days = ics.days() if days is None else days
        if days is None:
            return {}
        chosen = {**default_round_days(days), **staff_round_days(days)}
    except Exception:
        return {}
    allowed = set(days.before)
    return {k: d for k, d in chosen.items() if d in allowed}


def round_day(rnd: int, days=None, chosen: dict | None = None) -> _date | None:
    """The day a group round plays on, or None until the edition has dates."""
    from . import ics
    try:
        days = ics.days() if days is None else days
    except Exception:
        return None
    if days is None:
        return None
    chosen = round_days(days) if chosen is None else chosen
    return chosen.get(rnd, days.group)


def round_times(n: int | None = None, plan=None, moved: bool = True) -> dict[int, str]:
    """Group round number -> its timetable label; a round that spills across
    slots spans from its first slot's start to its last slot's end. For the live
    field a start staff set on /schedule replaces the timetable's."""
    plan = slot_plan(n) if plan is None else plan
    st = slot_times(n, plan)
    span: dict[int, list[int]] = {}
    for (rnd, _a, _b), slot in plan.items():
        span.setdefault(rnd, []).append(slot)
    out = {}
    for rnd, slots in span.items():
        lo, hi = min(slots), max(slots)
        out[rnd] = st[lo] if lo == hi else f"{st[lo].split(' – ')[0]} – {st[hi].split(' – ')[1]}"
    if n is None and moved:
        for rnd, start in round_starts().items():
            if rnd in out:
                out[rnd] = moved_label(out[rnd], start)
    return out


def _display_rows(plan) -> list[tuple]:
    rt = round_times(plan=plan)
    base = round_times(plan=plan, moved=False)
    out = []
    for off, time, label, kind, _slot in _timetable(plan=plan):
        rnd = int(label[6:]) if kind == "round" and label[6:].isdigit() and label.startswith("Round ") else None
        if rnd is not None and rt.get(rnd) and rt[rnd] != base.get(rnd):
            time, label = rt[rnd], f"{label} (moved)"
        out.append((off, time, label, kind))
    return out


def display_timetable(plan) -> list[tuple[str, str, str]]:
    """The live timetable with each moved round's row at its new time."""
    return [(time, label, kind) for _o, time, label, kind in _display_rows(plan)]


def timetable_days(plan) -> list[tuple[_date | None, list[tuple[str, str, str]]]]:
    """display_timetable() by calendar date, each date's rows in time order:
    [(date, rows)]. A row that starts past midnight sits under the date it starts
    on. An edition with no dates is a single group under None."""
    rows = _display_rows(plan)
    days = _event_days()
    if days is None:
        return [(None, [(t, lab, k) for _o, t, lab, k in rows])]
    rows = sorted(rows, key=lambda r: r[0] * 24 * 60 + (night_minutes(r[1]) or 0))
    out: dict[_date, list] = {}
    for off, t, lab, k in rows:
        out.setdefault(played_on(days.group + _timedelta(days=off), t), []).append((t, lab, k))
    return list(out.items())


def match_time(plan, st, rt, rnd: int, seed_a, seed_b):
    """Slot label for one group match, or its round's label if seeds are unknown."""
    if seed_a is not None and seed_b is not None:
        slot = plan.get((rnd, min(seed_a, seed_b), max(seed_a, seed_b)))
        if slot is not None:
            return _with_round_move(plan, st, rt, rnd, st.get(slot))
    return rt.get(rnd)


def _with_round_move(plan, st, rt, rnd: int, label):
    """A slot label shifted by however far staff moved its round's start."""
    first = min((s for (r, _a, _b), s in plan.items() if r == rnd), default=None)
    was, now = label_span(st.get(first)) if first else None, label_span(rt.get(rnd))
    sp = label_span(label)
    if not (was and now and sp) or was[0] == now[0]:
        return label
    d = now[0] - was[0]
    return f"{_clock(sp[0] + d)} – {_clock(sp[1] + d)}"


def team_schedule(team_id: int) -> list[dict]:
    """This team's group matches, normalized to us/opponent, in round order.
    Each carries the date it starts on (None until the edition has dates)."""
    from . import ics
    plan = slot_plan()
    st, rt = slot_times(plan=plan), round_times(plan=plan)
    try:
        days = ics.days()
    except Exception:
        days = None
    chosen = round_days(days) if days else {}
    out = []
    for m in get_matches():
        if team_id not in (m["team_a_id"], m["team_b_id"]):
            continue
        us_a = m["team_a_id"] == team_id
        result = None
        if m["status"] == "final" and m["winner_team_id"]:
            result = "W" if m["winner_team_id"] == team_id else "L"
        time = match_time(plan, st, rt, m["round"], m.get("a_seed"), m.get("b_seed"))
        event_day = round_day(m["round"], days, chosen) if days else None
        out.append({
            "round": m["round"], "time": time,
            "opponent": m["b_name"] if us_a else m["a_name"],
            "opp_tag": m["b_tag"] if us_a else m["a_tag"],
            "our_score": m["score_a"] if us_a else m["score_b"],
            "opp_score": m["score_b"] if us_a else m["score_a"],
            "result": result, "station": m["station"], "map": m["map"], "status": m["status"],
            "forfeit": result is not None and m["score_a"] is None and m["score_b"] is None,
            "id": m["id"], "day": played_on(event_day, time),
        })
    out.sort(key=lambda r: r["round"])
    return out


def set_station(match_id: int, station):
    """Admin: assign (or clear) the server/station number for a Saturday match."""
    from . import db
    db.execute("UPDATE lan_schedule SET station=%s WHERE id=%s AND edition=%s",
               (station, match_id, edition()))


def set_round_map(round_no: int, mapname):
    """Admin: set (or clear) the map for every match in a Saturday round —
    each round is one map for all of its matches."""
    from . import db
    db.execute("UPDATE lan_schedule SET `map`=%s WHERE round=%s AND edition=%s",
               (mapname, round_no, edition()))


# Philly 2026's pool, the one its archived vetoes ran on. Versioned server
# names, dod_ prefix dropped: dod_<name> is the changelevel target.
COMP_MAPS = [
    "harrington", "lennon5_b1", "anzio", "saints2_b3e",
    "thunder2", "railroad2_s9a", "armory_b6",
]


def map_pool() -> list[str]:
    """The running edition's map pool, in its order, in COMP_MAPS's spelling.
    Empty while the edition record names none: an old pool offered as this
    year's is worse than no list."""
    from . import terms
    try:
        pool = terms.edition_record(edition()).map_pool
    except Exception:
        pool = ()
    names = [m[4:] if m.startswith("dod_") else m for m in pool]
    return list(dict.fromkeys(n for n in names if n))

