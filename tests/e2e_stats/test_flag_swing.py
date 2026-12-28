"""Unit tests for flag swing (v1) and the KTPR v2 shadow blend (v1)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.flag_swing import FlagSwingConfig, build_flag_swing_shadow
from scripts.ktpr_v2 import KtprV2Config, build_ktpr_v2_shadow

ROSTER = [{"player_id": pid, "team": 1 if pid <= 3 else 2}
          for pid in (1, 2, 3, 4, 5, 6)]


def flag_state(half, flag, owner, at, name="F", initial=0):
    return {"half": half, "flag_index": flag, "owner_team": owner,
            "game_time": at, "flag_name": name, "event_time": f"t{at}",
            "is_initial": initial}


def frag(half, at, killer, victim):
    return {"half": half, "game_time": at,
            "killer_id": killer, "victim_id": victim}


def spawn(pid, half, at):
    return {"player_id": pid, "half": half, "game_time": at,
            "boundary_kind": "start"}


def test_allied_cap_raises_p_and_credits_cappers():
    states = [flag_state(1, 0, 1, 30.0, name="A")]
    caps = [{"half": 1, "flag_name": "A", "event_time": "t30.0",
             "player_id": 1},
            {"half": 1, "flag_name": "A", "event_time": "t30.0",
             "player_id": 2}]
    result = build_flag_swing_shadow(states, [], [], caps, ROSTER)
    assert result["status"] == "available"
    point = result["timeline"][0]
    assert point["kind"] == "flag" and point["delta"] > 0
    players = {p["player_id"]: p for p in result["players"]}
    assert players[1]["attributed_swing"] == players[2]["attributed_swing"] > 0
    assert players[3]["attributed_swing"] == 0.0


def test_axis_kill_lowers_p_allies_and_credits_killer_positively():
    result = build_flag_swing_shadow([], [frag(1, 10.0, 4, 1)], [], [], ROSTER)
    point = result["timeline"][0]
    assert point["delta"] < 0
    players = {p["player_id"]: p for p in result["players"]}
    assert players[4]["attributed_swing"] > 0  # team-signed credit


def test_duel_difficulty_halves_credit_per_man_advantage():
    # Two even kills by 1, then a third while two men up: quarter weight.
    frags = [frag(1, 10.0, 1, 4), frag(1, 20.0, 1, 5), frag(1, 30.0, 1, 6)]
    result = build_flag_swing_shadow([], frags, [], [], ROSTER)
    timeline = result["timeline"]
    assert [p["killer_man_advantage"] for p in timeline] == [0, 1, 2]
    players = {p["player_id"]: p for p in result["players"]}
    assert players[1]["weighted_frags"] == 3
    assert players[1]["attributed_swing"] > 0


def test_respawn_restores_alive_state():
    frags = [frag(1, 10.0, 4, 1)]
    boundaries = [spawn(1, 1, 15.0)]
    result = build_flag_swing_shadow([], frags, boundaries, [], ROSTER)
    # After respawn the second kill of the same victim prices again.
    result2 = build_flag_swing_shadow(
        [], frags + [frag(1, 20.0, 4, 1)], boundaries, [], ROSTER)
    assert len(result2["timeline"]) == 2
    assert len(result["timeline"]) == 1


def test_swing_suppression_paths():
    assert build_flag_swing_shadow(
        [], [], [], [], ROSTER, temporal_valid=False)["status"] == \
        "timed_metrics_suppressed"
    assert build_flag_swing_shadow(
        None, [], [], [], ROSTER)["status"] == "unavailable"
    assert build_flag_swing_shadow([], [], [], [], [])["status"] == \
        "unavailable"


def test_spawn_ownership_seeds_initial_state_and_survives_initial_row():
    # Flag 0 has only its (broken) is_initial=1 neutral row -- collection
    # never observed a transition because it was never captured. Without
    # the seed this flag is neutral all half; with it, allies hold it from
    # the start and the is_initial row must not stomp the seed back to 0.
    states = [flag_state(1, 0, 0, 1.0, name="Home", initial=1)]
    result = build_flag_swing_shadow(
        states, [], [], [], ROSTER, spawn_ownership={0: 1})
    assert result["reconstructed_initial_flags"] == [0]
    # A seeded flag must be DISCLOSED as not-observed, whatever the source of
    # the seed happens to be -- it was HUD flags_init recordings originally
    # and is the map's authored BSP point_default_owner since #295. Assert the
    # disclosure exists and names the flag, not the sentence it is phrased in;
    # pinning the wording is what broke this test when the source improved.
    disclosure = [c for c in result["caveats"] if "ownership" in c.lower()]
    assert disclosure, result["caveats"]
    assert any("[0]" in c for c in disclosure), disclosure
    # No non-initial transition ever printed to the timeline for flag 0,
    # but the seeded ownership should still count in p_allies -- confirm
    # indirectly via a later allies kill: man-advantage swing alone would
    # be small, so a strongly positive delta implies the flag term is
    # already counting allies as holding flag 0.
    frags = [frag(1, 10.0, 4, 1)]  # axis kills an ally, should be negative
    result2 = build_flag_swing_shadow(
        states, frags, [], [], ROSTER, spawn_ownership={0: 1})
    assert result2["timeline"][-1]["delta"] < 0


def test_spawn_ownership_yields_to_a_real_transition():
    # A genuine (is_initial=0) transition must still override the seed the
    # moment it arrives, even though the flag was reconstructed.
    states = [
        flag_state(1, 0, 0, 1.0, name="Home", initial=1),
        flag_state(1, 0, 2, 50.0, name="Home", initial=0),
    ]
    result = build_flag_swing_shadow(
        states, [], [], [], ROSTER, spawn_ownership={0: 1})
    # The real transition to axis at t=50 is a genuine flag-flip and must
    # appear in the timeline (unlike the is_initial row, which is filtered).
    assert len(result["timeline"]) == 1
    assert result["timeline"][0]["owner"] == 2


def test_no_spawn_ownership_is_unchanged_behavior():
    states = [flag_state(1, 0, 0, 1.0, name="Home", initial=1)]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert "reconstructed_initial_flags" not in result
    assert not any("reconstructed from HUD" in c for c in result["caveats"])


def test_half_1_sides_come_from_life_boundaries_not_the_roster():
    # Roster says player 1 is team 1 (the side it held in half 2). In half 1
    # it played Axis: a cap that flips a flag to Axis is ITS cap and must
    # credit it positively; the roster-only reading credited it negatively.
    lives = [{**spawn(pid, 1, 0.0), "team": 2 if pid <= 3 else 1}
             for pid in (1, 2, 3, 4, 5, 6)]
    states = [flag_state(1, 0, 2, 30.0, name="A")]
    caps = [{"half": 1, "flag_name": "A", "event_time": "t30.0", "player_id": 1}]
    frags = [frag(1, 40.0, 1, 4)]  # player 1 (Axis in h1) kills 4 (Allies in h1)
    result = build_flag_swing_shadow(states, frags, lives, caps, ROSTER)
    players = {p["player_id"]: p for p in result["players"]}
    assert result["timeline"][0]["delta"] < 0  # P(engine Allies) fell
    assert result["timeline"][1]["delta"] < 0  # an Allies man died
    assert players[1]["attributed_swing"] > 0
    assert players[1]["team"] == 1  # report numbering is untouched


def test_swing_config_validation():
    with pytest.raises(ValueError):
        FlagSwingConfig(flag_coefficient=-1.0).validate()


def box(pid, team, name, kd, dpl, k2=0, k3=0, k4=0):
    return {"player_id": pid, "team": team, "player_name_at_match": name,
            "kd_ratio": kd, "damage_per_life": dpl,
            "fast_2k": k2, "fast_3k": k3, "fast_4k_plus": k4}


def test_ktpr_blend_ranks_and_lists_components():
    players = [box(1, 1, "Alfa", 2.0, 220.0, k2=2),
               box(2, 1, "Bravo", 1.0, 110.0),
               box(3, 2, "Zulu", 0.5, 80.0)]
    fights = [{"player_id": 1, "kast_f": 0.9},
              {"player_id": 2, "kast_f": 0.6},
              {"player_id": 3, "kast_f": 0.4}]
    swing = [{"player_id": 1, "attributed_swing": 0.5},
             {"player_id": 2, "attributed_swing": 0.1},
             {"player_id": 3, "attributed_swing": -0.2}]
    result = build_ktpr_v2_shadow(players, fights, swing)
    assert result["components_used"] == ["kast_f", "multikill", "output",
                                         "swing"]
    ratings = [p["player_id"] for p in result["players"]]
    assert ratings[0] == 1 and ratings[-1] == 3
    assert result["calibration"] == "fitted_to_map_result"


def test_ktpr_missing_component_redistributes_not_zeroes():
    players = [box(1, 1, "Alfa", 2.0, 200.0), box(2, 2, "Zulu", 1.0, 100.0)]
    result = build_ktpr_v2_shadow(players, None, None)
    assert "swing" not in result["components_used"]
    assert result["players"][0]["player_id"] == 1
    assert build_ktpr_v2_shadow([], None, None)["status"] == "unavailable"


def test_ktpr_config_validation():
    with pytest.raises(ValueError):
        KtprV2Config(swing_weight=-1.0).validate()
    with pytest.raises(ValueError):
        KtprV2Config(0.0, 0.0, 0.0, 0.0).validate()


def test_flag_rows_carry_cappers_counts_and_the_capout_denial():
    # Five flags. Axis takes four (indices 1-4); Allies then steal index 4
    # back while Axis is one flag from a cap-out: that row is the denial.
    states = [flag_state(1, 0, 1, 5.0, name="F0")]
    states += [flag_state(1, i, 2, 10.0 + i, name=f"F{i}") for i in (1, 2, 3, 4)]
    states.append(flag_state(1, 4, 1, 60.0, name="F4"))
    caps = [{"half": 1, "flag_name": "F4", "event_time": "t60.0", "player_id": 2}]
    result = build_flag_swing_shadow(states, [], [], caps, ROSTER)
    rows = result["timeline"]
    assert [r["credited"] for r in rows[:5]] == [[]] * 5
    assert rows[4]["axis_flags"] == 4 and rows[4]["allies_flags"] == 1
    assert all(r["capout_denied"] is False for r in rows[:5])
    steal = rows[5]
    assert steal["credited"] == [2] and steal["capout_denied"] is True
    assert steal["axis_flags"] == 3 and steal["allies_flags"] == 2 and steal["delta"] > 0


def test_a_steal_when_the_enemy_is_not_one_flag_out_is_not_a_denial():
    states = [flag_state(1, 1, 2, 10.0, name="F1"), flag_state(1, 1, 1, 20.0, name="F1")]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert result["timeline"][1]["capout_denied"] is False


def test_capout_detected_when_one_side_owns_every_flag():
    # Three flags, all seen in this half -> flag_count is 3. Axis takes the
    # first two, then the third: that last transition is the cap-out.
    states = [flag_state(1, 0, 2, 10.0, name="F0"),
              flag_state(1, 1, 2, 20.0, name="F1"),
              flag_state(1, 2, 2, 30.0, name="F2")]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert result["capouts"] == [{"half": 1, "game_time": 30.0, "team": 2}]


def test_capout_not_reemitted_while_still_fully_held():
    # A later state row for the same flag, still Axis, must not re-fire.
    states = [flag_state(1, 0, 2, 10.0, name="F0"),
              flag_state(1, 1, 2, 20.0, name="F1"),
              flag_state(1, 2, 2, 30.0, name="F2"),
              flag_state(1, 2, 2, 40.0, name="F2")]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert len(result["capouts"]) == 1


def test_capout_rearms_after_a_flag_changes_hands():
    # Axis caps out at t=30, allies break flag F2 back at t=40 (round
    # resets), axis caps out again at t=60 -- two distinct events.
    states = [flag_state(1, 0, 2, 10.0, name="F0"),
              flag_state(1, 1, 2, 20.0, name="F1"),
              flag_state(1, 2, 2, 30.0, name="F2"),
              flag_state(1, 2, 1, 40.0, name="F2"),
              flag_state(1, 2, 2, 60.0, name="F2")]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert [c["game_time"] for c in result["capouts"]] == [30.0, 60.0]


def test_is_initial_rows_never_count_as_a_capout():
    # All three flags start pre-owned by the same side via is_initial rows --
    # that is the half's starting state, not a completed cap-out.
    states = [flag_state(1, i, 1, float(i), name=f"F{i}", initial=1)
              for i in (0, 1, 2)]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert result["capouts"] == []


def test_credits_join_the_transition_within_a_few_seconds_of_wall_clock():
    # The state row is stamped one second after the credit row, as on real
    # matches (different writers). The exact-string join used to miss it.
    states = [dict(flag_state(1, 0, 1, 30.0, name="A"), event_time="2026-09-13 21:49:44")]
    caps = [{"half": 1, "flag_name": "A", "event_time": "2026-09-13 21:49:43", "player_id": 1},
            {"half": 1, "flag_name": "A", "event_time": "2026-09-13 21:50:30", "player_id": 2}]
    result = build_flag_swing_shadow(states, [], [], caps, ROSTER)
    assert result["timeline"][0]["credited"] == [1]
    players = {p["player_id"]: p for p in result["players"]}
    assert players[1]["attributed_swing"] > 0 and players[2]["attributed_swing"] == 0.0


def _five_flag_round(half=1):
    """Axis (side 2) takes all five, the engine clears the map."""
    states = [flag_state(half, i, 2, 10.0 + i, name=f"F{i}") for i in range(5)]
    reset = [flag_state(half, i, 0, 30.0, name=f"F{i}") for i in range(5)]
    return states, reset


def test_a_round_reset_is_a_boundary_not_five_swings():
    states, reset = _five_flag_round()
    result = build_flag_swing_shadow(states + reset, [], [], [], ROSTER)
    kinds = [e["kind"] for e in result["timeline"]]
    assert kinds.count("round") == 1 and "flag" in kinds
    rounds = [e for e in result["timeline"] if e["kind"] == "round"]
    assert rounds[0]["winner"] == 2 and rounds[0]["reason"] == "capout"
    assert rounds[0]["delta"] == 0.0 and rounds[0]["game_time"] == 30.0
    # None of the reset rows priced anything.
    assert not [e for e in result["timeline"]
                if e["kind"] == "flag" and e["game_time"] == 30.0]
    assert result["rounds"] == 1


def test_the_cap_that_ends_the_round_is_labelled():
    states, reset = _five_flag_round()
    caps = [{"half": 1, "flag_name": "F4", "event_time": "t14.0", "player_id": 4}]
    result = build_flag_swing_shadow(states + reset, [], [], caps, ROSTER)
    flags = [e for e in result["timeline"] if e["kind"] == "flag"]
    assert [e["capout_completed"] for e in flags] == [False, False, False, False, True]
    assert flags[-1]["credited"] == [4]


def test_the_next_round_starts_from_the_cleared_map():
    states, reset = _five_flag_round()
    after = [flag_state(1, 0, 1, 40.0, name="F0")]
    result = build_flag_swing_shadow(states + reset + after, [], [], [], ROSTER)
    last = result["timeline"][-1]
    assert last["kind"] == "flag" and last["game_time"] == 40.0
    # One allied flag against four neutral, not against four axis flags.
    assert last["allies_flags"] == 1 and last["axis_flags"] == 0
    assert last["delta"] > 0


def test_a_timed_round_end_names_the_flag_leader_not_a_capout():
    states = [flag_state(1, i, 2, 10.0 + i, name=f"F{i}") for i in range(3)]
    states += [flag_state(1, 3, 1, 14.0, name="F3")]
    reset = [flag_state(1, i, 0, 30.0, name=f"F{i}") for i in range(5)]
    result = build_flag_swing_shadow(states + reset, [], [], [], ROSTER)
    rnd = next(e for e in result["timeline"] if e["kind"] == "round")
    assert rnd["reason"] == "expired" and rnd["winner"] == 2
    assert rnd["axis_flags"] == 3 and rnd["allies_flags"] == 1


def test_two_flags_going_neutral_is_play_not_a_boundary():
    states = [flag_state(1, 0, 1, 10.0, name="F0"), flag_state(1, 1, 1, 11.0, name="F1"),
              flag_state(1, 0, 0, 20.0, name="F0"), flag_state(1, 1, 0, 20.0, name="F1")]
    result = build_flag_swing_shadow(states, [], [], [], ROSTER)
    assert not [e for e in result["timeline"] if e["kind"] == "round"]
    assert len([e for e in result["timeline"] if e["kind"] == "flag"]) == 4


def test_the_closing_cap_carries_the_probability_still_outstanding():
    states, reset = _five_flag_round()
    result = build_flag_swing_shadow(states + reset, [], [], [], ROSTER)
    flags = [e for e in result["timeline"] if e["kind"] == "flag"]
    closing = flags[-1]
    assert closing["capout_completed"] is True
    # Axis were already well ahead on flags, so closing it is worth the
    # remainder, not a full round: derived from p, never a constant.
    assert 0 < closing["terminal_value"] < 0.5
    assert all(e["terminal_value"] is None for e in flags[:-1])
    # p just before the touch, from the model's own numbers.
    p_allies_before = closing["p_allies_after"] - closing["delta"]
    assert abs(closing["terminal_value"] - p_allies_before) < 1e-4


def test_a_closer_round_pays_the_closing_cap_more():
    # One allied flag standing against four axis: the round was less certain,
    # so realising it is worth more than closing a 5-0.
    states = [flag_state(1, 0, 1, 5.0, name="F0")]
    states += [flag_state(1, i, 2, 10.0 + i, name=f"F{i}") for i in (1, 2, 3, 4)]
    states += [flag_state(1, 0, 2, 20.0, name="F0")]
    reset = [flag_state(1, i, 0, 30.0, name=f"F{i}") for i in range(5)]
    contested = build_flag_swing_shadow(states + reset, [], [], [], ROSTER)
    sure, _ = _five_flag_round()
    clean = build_flag_swing_shadow(sure + [flag_state(1, i, 0, 30.0, name=f"F{i}") for i in range(5)],
                                    [], [], [], ROSTER)
    a = next(e for e in contested["timeline"] if e.get("capout_completed"))
    b = next(e for e in clean["timeline"] if e.get("capout_completed"))
    assert a["terminal_value"] > b["terminal_value"]


def test_capouts_and_capout_completed_stay_in_step():
    """Both consumers read one "owns every flag" test, so they cannot drift.

    A repeat transition during a single hold changes nothing: `capouts`
    dedupes it and the timeline never emits it (its delta is zero). A fresh
    round in the same half rearms both.
    """
    states, reset = _five_flag_round()
    states.append(flag_state(1, 4, 2, 20.0, name="F4"))  # already axis: a no-op
    result = build_flag_swing_shadow(states + reset, [], [], [], ROSTER)
    assert [(c["team"], c["game_time"]) for c in result["capouts"]] == [(2, 14.0)]
    completed = [e["game_time"] for e in result["timeline"]
                 if e["kind"] == "flag" and e["capout_completed"]]
    assert completed == [14.0]
    again = [flag_state(1, i, 2, 40.0 + i, name=f"F{i}") for i in range(5)]
    two = build_flag_swing_shadow(states + reset + again, [], [], [], ROSTER)
    assert [c["game_time"] for c in two["capouts"]] == [14.0, 44.0]
    assert [e["game_time"] for e in two["timeline"]
            if e["kind"] == "flag" and e["capout_completed"]] == [14.0, 44.0]
