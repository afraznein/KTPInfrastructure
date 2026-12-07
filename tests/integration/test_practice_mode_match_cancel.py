"""KTPPracticeMode: a match started from practice and cancelled before it goes live.

When practice sees a match begin it exits WITHOUT restoring `mp_timelimit`:
KTPMatchHandler's go-live map config sets the real limit, and restoring during
pre-start could end the map. Practice then polls every 5 s; if the match goes
inactive without `ktp_match_start` ever firing, it restores the limit itself
(KTPPracticeMode 1.4.11, `afraznein/KTPPracticeMode`#12). Before that, a match
cancelled in pre-start left `mp_timelimit` at practice's 99 until the next map.

The case:

    enter practice, put KTPMatchHandler in pre-start (`amx_ktp_test_setup_match`),
    wait for practice's own poll to hand off (practice=0, awaiting_match_live=1,
    `mp_timelimit` still 99), clear the match without going live
    (`amx_ktp_test_reset`), wait for the handoff watch, and check `mp_timelimit`
    is back to its starting value.

Environment: the same KTP_TEST_MODE KTPPracticeMode build as
`test_practice_mode_enter_exit.py` (1.4.12+, which carries the handoff watch and
`amx_ktp_prac_test_state`), with the same gate: SKIP until it is staged, FAIL once
the stage manifest records 1.4.12+ and the commands are missing.
"""
from __future__ import annotations

import re
import time

import pytest

from ._timing import scaled
from .match_flow import MatchDriver, MatchType
from .test_practice_mode_enter_exit import (
    PRACTICE_TIMELIMIT,
    START_TIMELIMIT,
    _cvar,
    _enter,
    practice_session,
)

_STATE = re.compile(
    r"TEST state practice=(?P<practice>\d) awaiting_match_live=(?P<awaiting>\d) "
    r"saved_timelimit=(?P<saved>-?[\d.]+)"
)
# Practice polls the match every 5 s, both before the handoff and after it.
_POLL_WINDOW = 15.0
# One step of the %.2f the state line is printed with, plus float slack.
_PRINT_STEP = 0.011


def _state(hlds) -> dict:
    reply = hlds.rcon("amx_ktp_prac_test_state")
    m = _STATE.search(reply)
    assert m, f"amx_ktp_prac_test_state gave no state line:\n{reply}"
    return {"practice": int(m["practice"]), "awaiting": int(m["awaiting"]),
            "saved": float(m["saved"])}


def _wait_state(hlds, done, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    state = _state(hlds)
    while not done(state) and time.monotonic() < deadline:
        time.sleep(0.5)
        state = _state(hlds)
    return state


def _timelimit(hlds) -> float | None:
    value = _cvar(hlds, "mp_timelimit")
    return float(value) if value is not None else None


@pytest.fixture()
def practice(hlds):
    with practice_session(hlds):
        yield


def test_match_cancelled_before_live_restores_the_timelimit(hlds, practice):
    driver = MatchDriver(hlds)
    assert _timelimit(hlds) == START_TIMELIMIT

    _enter(hlds)
    try:
        # One rcon after the enter, well inside the 5 s empty-server poll.
        driver.setup_match(MatchType.COMPETITIVE)

        handed = _wait_state(hlds, lambda s: s["practice"] == 0, scaled(_POLL_WINDOW))
        assert handed["practice"] == 0, f"practice never saw the pre-start match: {handed}"
        assert handed["awaiting"] == 1, (
            f"practice exited without handing mp_timelimit to the match ({handed}); "
            f"awaiting_match_live=0 here usually means the empty-server poll won the race "
            f"against setup_match"
        )
        # The plugin prints saved_timelimit with %.2f, which AMXX can render 987.5 as 987.49.
        assert abs(handed["saved"] - START_TIMELIMIT) <= _PRINT_STEP, handed
        assert _timelimit(hlds) == PRACTICE_TIMELIMIT, (
            "mp_timelimit was restored during pre-start, which can end the map before go-live")

        driver.reset()  # the match ends without ktp_match_start

        settled = _wait_state(hlds, lambda s: s["awaiting"] == 0, scaled(_POLL_WINDOW))
        assert settled["awaiting"] == 0, f"the handoff watch never noticed the cancel: {settled}"
        assert _timelimit(hlds) == START_TIMELIMIT, (
            f"a match cancelled before go-live left mp_timelimit at {_timelimit(hlds)}, "
            f"not the {START_TIMELIMIT} practice saved")
        assert _cvar(hlds, "sv_cheats") == "0"
    finally:
        # Leave no armed watch behind to rewrite mp_timelimit during a later test.
        driver.reset()
        _wait_state(hlds, lambda s: s["awaiting"] == 0, scaled(_POLL_WINDOW))
