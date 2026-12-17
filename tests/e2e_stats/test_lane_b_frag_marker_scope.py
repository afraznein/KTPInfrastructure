"""The frag-marker scope check reads the log only up to the first post-match scenario.

The door scenario changes the map and lets bots fight with no match open, so its frags carry
no match context. Those are excluded; a bad marker anywhere before that point still fails.
"""

from scripts.lane_b_e2e import POST_MATCH_PLAY_SCENARIOS, frag_marker_log
from tests.e2e_stats import log_invariants as li

TS = "L 11/30/2026 - 21:20:00: "
MATCH_START = TS + 'KTP_MATCH_START (matchid "report-TEST") (map "dod_anzio") (half "1st")'
MATCH_END = TS + 'KTP_MATCH_END (matchid "report-TEST") (map "dod_anzio") (status "test")'
CONTEXTS = {"report": {"match_id": "report-TEST", "half": 1, "start_epoch": 100,
                       "end_epoch": 120, "producer_activation_epoch": 103}}


def _marker(killer, victim, *, matchid, half, epoch):
    return (TS + f'"{killer}<2><BOT><Allies>" triggered "frag_context" against '
            f'"{victim}<9><BOT><Axis>" with "garand" (headshot "0") '
            f'(matchid "{matchid}") (half "{half}") (event_epoch "{epoch}") (sequence "4")')


GOOD = _marker("Leon", "Arthas", matchid="report-TEST", half=1, epoch=110)
# The shape the 11-30 door run produced: no match open, a clock after every match.
NO_MATCH = _marker("Lara", "Arthas", matchid="-", half=0, epoch=144)
# A marker inside the match that names the wrong half: a real producer fault.
WRONG_HALF = _marker("Jill", "Seymour", matchid="report-TEST", half=2, epoch=112)


def _mismatches(text):
    evidence = li.producer_marker_scopes(text, 'triggered "frag_context"', contexts=CONTEXTS)
    return evidence["context_mismatches"] + evidence["foreign_context"]


def _log(*lines):
    return "\n".join(lines)


def test_the_door_marker_shape_fails_the_check_when_it_is_read():
    # Control: without the cut, the door's markers are exactly what failed run 46514092325.
    assert _mismatches(_log(MATCH_START, GOOD, MATCH_END, NO_MATCH)) == [NO_MATCH]


def test_markers_after_the_door_scenario_begins_are_not_read():
    lines = [MATCH_START, GOOD, MATCH_END, "rcon changelevel dod_thunder2", NO_MATCH]
    report = {"door_hold_scenario": {"log_line_offset": 4}}
    assert _mismatches(frag_marker_log(_log(*lines), report)) == []


def test_a_bad_marker_before_the_door_scenario_still_fails():
    lines = [MATCH_START, GOOD, WRONG_HALF, MATCH_END, NO_MATCH, "door play", NO_MATCH]
    report = {"door_hold_scenario": {"log_line_offset": 5}}
    found = _mismatches(frag_marker_log(_log(*lines), report))
    # Both the in-match fault and the stray marker written before door play are still caught.
    assert WRONG_HALF in found and NO_MATCH in found
    assert len(found) == 2


def test_a_normal_run_reads_the_whole_log():
    text = _log(MATCH_START, GOOD, WRONG_HALF, MATCH_END, NO_MATCH)
    assert frag_marker_log(text, {}) == text
    assert frag_marker_log(text, {"door_hold_scenario": {"status": "not_exercised"}}) == text
    assert len(_mismatches(frag_marker_log(text, {}))) == 2


def test_the_earliest_post_match_scenario_wins():
    text = _log("a", "b", "c", "d", "e")
    report = {"grenade_loadout_scenario": {"log_line_offset": 3},
              "door_hold_scenario": {"log_line_offset": 2}}
    assert frag_marker_log(text, report) == "a\nb"
    assert set(POST_MATCH_PLAY_SCENARIOS) == {"grenade_loadout_scenario", "door_hold_scenario"}
