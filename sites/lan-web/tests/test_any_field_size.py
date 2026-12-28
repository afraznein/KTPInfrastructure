"""Every supported field size gets a valid group stage, venue fit and bracket,
and the hand-built 10-12 tables stay exactly as they were."""
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from app import bracket as B
from app import schedule as S
from app import stations

SIZES = range(S.MIN_TEAMS, S.MAX_TEAMS + 1)
LEGACY = json.loads((Path(__file__).parent / "fixtures" / "legacy_10_12.json").read_text(encoding="utf-8"))


def _plain(obj):
    return json.loads(json.dumps(obj))


def _minutes(clock: str) -> int:
    t = datetime.strptime(clock.strip(), "%I:%M %p")
    return t.hour * 60 + t.minute


# ── the hand-built field sizes are untouched ──────────────────────────────
@pytest.mark.parametrize("n", [10, 11, 12])
def test_legacy_schedule_and_layout_unchanged(n):
    assert _plain(S.schedule_for(n)) == LEGACY["schedules"][str(n)]
    assert _plain(B.layout_for(n)) == LEGACY["layouts"][str(n)]
    assert S._default_timetable(S.slot_plan(n)) is S.SATURDAY_TIMETABLE
    assert B.sunday_timetable(n) is B.SUNDAY_TIMETABLE
    assert B.bye_count(n) == 16 - n
    assert B.first_round_name(n) == "Quarterfinals"


def test_legacy_constants_unchanged():
    assert _plain(S.DRAW_CHOICES) == LEGACY["draws"]
    assert _plain(S.SATURDAY_TIMETABLE) == LEGACY["saturday_timetable"]
    assert _plain(B.SUNDAY_TIMETABLE) == LEGACY["sunday_timetable"]


@pytest.mark.parametrize("n", [10, 11, 12])
def test_legacy_round_times_unchanged(n):
    legacy = [t for t, _l, kind in LEGACY["saturday_timetable"] if kind == "round"]
    assert S.round_times(n) == {i: t for i, t in enumerate(legacy, 1)}


# ── group stage ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("n", SIZES)
def test_group_stage_pairs_byes_and_games(n):
    rounds = S.schedule_for(n)
    want = S.group_rounds(n)
    assert len(rounds) == want

    pairs = [tuple(sorted(p)) for rnd in rounds for p in rnd]
    assert len(pairs) == len(set(pairs)), "a pair meets twice"
    assert all(1 <= x <= n for p in pairs for x in p)

    byes = Counter()
    for rnd in rounds:
        present = [x for p in rnd for x in p]
        assert len(present) == len(set(present)), "a team plays twice in one round"
        assert len(rnd) == n // 2
        missing = set(range(1, n + 1)) - set(present)
        assert len(missing) == n % 2
        byes.update(missing)
    assert all(c <= 1 for c in byes.values()), "a team byes twice"

    games = Counter(x for p in pairs for x in p)
    if n % 2 == 0:
        assert set(games.values()) == {want}
        assert not byes
    else:
        assert all(games[s] == want - byes[s] for s in range(1, n + 1))
        assert sum(byes.values()) == want


@pytest.mark.parametrize("n", SIZES)
def test_group_stage_closes_on_one_v_two(n):
    assert (1, 2) in [tuple(sorted(p)) for p in S.schedule_for(n)[-1]]


@pytest.mark.parametrize("n", [n for n in SIZES if n >= 9])
def test_top_four_kept_apart_until_round_four(n):
    for rnd in S.schedule_for(n)[:3]:
        assert not any(a <= 4 and b <= 4 for a, b in rnd)


def test_generated_draw_is_deterministic():
    S.generated_schedule.cache_clear()
    first = S.generated_schedule(17)
    S.generated_schedule.cache_clear()
    assert S.generated_schedule(17) == first


def test_generated_draw_is_no_less_even_than_the_hand_tables():
    # Measured on 11 and 12, the generator's own neighbours, by the same yardstick.
    for n in (11, 12):
        hand = S.opponent_spread(S.SCHEDULES[n], n)
        assert S.opponent_spread(S.generated_schedule(n), n) <= hand


# ── venue fit on Saturday ─────────────────────────────────────────────────
def test_venue_capacity():
    assert stations.match_capacity() == 7
    assert stations.match_capacity(60, 5) == 6


@pytest.mark.parametrize("n", SIZES)
def test_slots_fit_the_venue_and_keep_round_order(n):
    plan = S.slot_plan(n)
    rounds = S.schedule_for(n)
    assert len(plan) == sum(len(r) for r in rounds)
    per_slot = Counter(plan.values())
    assert max(per_slot.values()) <= stations.match_capacity()
    seen = {}
    for (rnd, a, b), slot in sorted(plan.items()):
        for team in (a, b):
            assert seen.get((team, slot)) is None, "a team plays twice in one slot"
            seen[(team, slot)] = rnd
    for team in range(1, n + 1):
        order = sorted((slot, rnd) for (t, slot), rnd in seen.items() if t == team)
        assert [r for _s, r in order] == sorted(r for _s, r in order)
    if n // 2 <= stations.match_capacity():
        assert all(slot == rnd for (rnd, _a, _b), slot in plan.items())


@pytest.mark.parametrize("n", SIZES)
def test_saturday_timetable_matches_the_slots(n):
    table = [(time, label, kind) for _off, time, label, kind, _slot in S._timetable(n)]
    slots = max(S.slot_plan(n).values())
    assert sum(1 for _t, _l, kind in table if kind == "round") == slots
    ends = []
    for t, _l, _k in table:
        _a, b = S.label_span(t)                     # the .ics feed must parse every row
        ends.append(b)
    assert max(ends) <= 21 * 60
    assert set(S.round_times(n)) == set(range(1, len(S.schedule_for(n)) + 1))


# ── Sunday bracket ────────────────────────────────────────────────────────
def _play_out(n, upset=frozenset(), lay=None):
    lay = lay or B.layout_for(n)
    out, played = {}, Counter()

    def side(src):
        kind, ref = src.split(":")
        if kind == "seed":
            return int(ref)
        if ref in out:
            w, l = out[ref]
            return w if kind == "W" else l
        return None

    changed = True
    while changed:
        changed = False
        for m in lay["matches"]:
            if m["key"] in out:
                continue
            a, b = side(m["a"]), side(m["b"])
            if a and b:
                w = max(a, b) if m["key"] in upset else min(a, b)
                out[m["key"]] = (w, b if w == a else a)
                played.update((a, b))
                changed = True
    assert len(out) == len(lay["matches"]), "a match never resolved"
    return {pl: side(src) for pl, src in lay["placement"]}, played, out


@pytest.mark.parametrize("n", SIZES)
def test_bracket_ranks_every_team_exactly_once(n):
    places, played, _ = _play_out(n)
    assert sorted(places) == list(range(1, n + 1))
    assert sorted(places.values()) == list(range(1, n + 1))
    assert places[1] == 1 and places[2] == 2
    assert all(played[t] >= 1 for t in range(1, n + 1)), "a team never plays Sunday"
    lay = B.layout_for(n)
    upsets = {m["key"] for m in lay["matches"][::2]}
    places, _, _ = _play_out(n, frozenset(upsets))
    assert sorted(places.values()) == list(range(1, n + 1))


@pytest.mark.parametrize("n", SIZES)
def test_bracket_byes_and_play_in(n):
    lay = B.layout_for(n)
    pi = [m for m in lay["matches"] if m["stage"] == "PI"]
    direct = {int(src.split(":")[1]) for m in lay["matches"] if m["stage"] != "PI"
              for src in (m["a"], m["b"]) if src.startswith("seed:")}
    in_pi = {int(src.split(":")[1]) for m in pi for src in (m["a"], m["b"])}
    assert direct | in_pi == set(range(1, n + 1)) and not direct & in_pi
    if pi:
        assert direct == set(range(1, B.bye_count(n) + 1))
        assert all(m["best_of"] == 1 for m in pi)
    else:
        assert B.bye_count(n) == 0
    first = [m for m in lay["matches"] if m["bracket"] == "upper" and m["stage"] != "PI"]
    size = 2 * sum(1 for m in first if m["stage"] == first[0]["stage"])
    assert size & (size - 1) == 0 and size <= n < 2 * size


@pytest.mark.parametrize("n", SIZES)
def test_bracket_keys_fit_the_schema(n):
    for m in B.layout_for(n)["matches"]:
        assert len(m["key"]) <= 8                     # lan_bracket.mkey VARCHAR(8)
        assert len(m["stage"]) <= 16                  # lan_bracket.stage VARCHAR(16)
    keys = [m["key"] for m in B.layout_for(n)["matches"]]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("n", [n for n in SIZES if n not in B.LAYOUTS])
def test_generated_sunday_fits_the_venue_and_the_day(n):
    # A 108-seat room (nine at once); at the 90-seat fallback a field past 15 runs over.
    cap = stations.match_capacity(108)
    lay = B.layout_for(n, cap)
    by = {m["key"]: m for m in lay["matches"]}
    span = {k: (_minutes(t), _minutes(t) + 60 * by[k]["best_of"]) for k, t in lay["times"].items()}
    assert set(span) == set(by)
    for k, (start, _end) in span.items():
        for src in (by[k]["a"], by[k]["b"]):
            if not src.startswith("seed:"):
                assert span[src.split(":")[1]][1] <= start, f"{k} starts before its feeder ends"
    for minute in range(min(s for s, _ in span.values()), max(e for _, e in span.values()), 60):
        live = sum(1 for s, e in span.values() if s <= minute < e)
        assert live <= cap
    final_start, final_end = span["F"]
    assert all(e <= final_start for k, (_s, e) in span.items() if k != "F")
    assert final_end <= _minutes("11:30 PM")
    assert _minutes(B.sunday_timetable(n, cap)[0][0].split(" – ")[0]) >= _minutes("8:00 AM")


@pytest.mark.parametrize("n", [n for n in SIZES if n not in B.LAYOUTS])
def test_generated_loser_groups_are_reseeded(n):
    """Each first placement round pairs strongest v weakest expected seed, the rule
    the hand layouts' lower semifinals were corrected to."""
    _, _, out = _play_out(n)
    lay = B.layout_for(n)
    for g in lay["consolation_groups"]:
        if g["title"] != "Round 1" or len(g["mkeys"]) < 2:
            continue
        sums = {sum(out[k]) for k in g["mkeys"]}
        assert len(sums) == 1, f"N={n} {g['tier']} unbalanced: {[out[k] for k in g['mkeys']]}"


def test_generated_layout_matches_hand_layout_shape():
    """Built at 12, the generator lands on the same pairings as the hand layout."""
    gen, hand = B.generated_layout(12), B.LAYOUTS[12]

    def pairs(lay):
        return {frozenset((m["a"], m["b"])) for m in lay["matches"] if m["stage"] == "PI"}
    assert pairs(gen) == pairs(hand)
    assert _play_out(12, lay=gen)[0] == _play_out(12)[0] == {p: p for p in range(1, 13)}
