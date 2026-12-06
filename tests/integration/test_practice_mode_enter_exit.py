"""KTPPracticeMode: entering and leaving practice puts the server back as it was.

`.practice` saves `mp_timelimit`, sets it to 99, turns `sv_cheats` on and appends
" - PRACTICE" to the hostname; every non-match exit undoes all three. Until the
test-mode build gained `amx_ktp_prac_test_enter` / `amx_ktp_prac_test_exit`
(KTPPracticeMode 1.4.12, `afraznein/KTPPracticeMode`#13) the only lever here was
`amx_ktp_prac_test_enable`, which flips the flag and nothing else, so that round
trip never ran under test.

Two cases:

    round trip  -- enter, check the three practice values, exit, check all three
                   are back to their starting values.
    match name  -- enter, then write a match hostname (" - KTP - PENDING", what
                   KTPMatchHandler writes for a `.ktp` typed during practice),
                   exit, and check the hostname is left alone. Before 1.4.12 the
                   exit wrote the cached base name over it.

Environment:
    - KTPPracticeMode.amxx TEST-MODE build (1.4.12+, KTP_TEST_MODE=1), staged with
      scripts/stage-runner.py. Until it is, both cases SKIP. Once the stage
      manifest records 1.4.12 or later, a build without the commands FAILS
      instead, so a staged build that never loads cannot hide as a skip.

The server is empty, and practice auto-exits an empty server on a 5 s poll, so
each case finishes its enter-check-exit inside that window (a handful of rcons).
"""
from __future__ import annotations

import contextlib
import re

import pytest

from . import _stage_manifest

PLUGIN = "KTPPracticeMode.amxx"
FLOOR = "1.4.12"
_STAGED = _stage_manifest.expected_version(PLUGIN, "KTP_EXPECTED_PRACTICEMODE_VERSION", "1.4.6")
_STAGED_HAS_HOOKS = _stage_manifest.as_tuple(_STAGED) >= _stage_manifest.as_tuple(FLOOR)

PRACTICE_SUFFIX = " - PRACTICE"
PENDING_SUFFIX = " - KTP - PENDING"
PRACTICE_TIMELIMIT = 99.0
# Not 99 and not the test cfg's 999, so a skipped restore cannot match by chance;
# fractional because the restore once went through an integer.
START_TIMELIMIT = 987.5

_RESTORED = ("hostname", "mp_timelimit", "sv_cheats")
_CVAR_RE = r'"{name}" is "(?P<v>[^"]*)"'
_EXIT_REPLY = "[KTPPracticeMode] TEST exit"


def _cvar(hlds, name: str) -> str | None:
    m = re.search(_CVAR_RE.format(name=re.escape(name)), hlds.rcon(name))
    return m.group("v") if m else None


def _snapshot(hlds) -> dict:
    timelimit = _cvar(hlds, "mp_timelimit")
    return {
        "hostname": _cvar(hlds, "hostname"),
        "mp_timelimit": float(timelimit) if timelimit is not None else None,
        "sv_cheats": _cvar(hlds, "sv_cheats"),
    }


def _enter(hlds) -> None:
    reply = hlds.rcon("amx_ktp_prac_test_enter")
    assert "TEST enter entered=1" in reply, (
        f"amx_ktp_prac_test_enter did not enter practice (a match active, or already "
        f"in practice):\n{reply}"
    )


def _exit(hlds, reason: int = 0) -> None:
    reply = hlds.rcon(f"amx_ktp_prac_test_exit {reason}")
    assert f"TEST exit reason={reason}" in reply, (
        f"amx_ktp_prac_test_exit {reason} did not run the exit. "
        f"'skipped=not_in_practice' means practice had already ended, most likely "
        f"the 5 s empty-server auto-exit beating a slow rcon:\n{reply}"
    )


@contextlib.contextmanager
def practice_session(hlds):
    """Skip unless the test-mode build has the enter/exit commands; fail if the
    manifest says such a build was staged and they are missing.

    One warm-up round trip first: the plugin builds the practice hostname from a
    base name it cached at boot, while an earlier match-flow test may have left a
    match suffix on the live hostname. After one exit the hostname is that base.
    """
    probe = hlds.rcon("amx_ktp_prac_test_exit 0")
    if _EXIT_REPLY not in probe:
        why = ("KTPPracticeMode has no amx_ktp_prac_test_exit (not loaded, or a "
               f"build older than {FLOOR})")
        if _STAGED_HAS_HOOKS:
            pytest.fail(f"the stage manifest records KTPPracticeMode {_STAGED} "
                        f"({_stage_manifest.source()}) but {why}. Check plugins.ini on "
                        f"the runner, or restage the test-mode build.\n{probe}",
                        pytrace=False)
        pytest.skip(f"{why}. OWED: stage the KTP_TEST_MODE KTPPracticeMode build "
                    f"({FLOOR}+) with scripts/stage-runner.py; runner holds {_STAGED}.")

    saved = {name: _cvar(hlds, name) for name in _RESTORED}
    try:
        hlds.rcon(f"mp_timelimit {START_TIMELIMIT}")
        hlds.rcon("sv_cheats 0")
        _enter(hlds)
        _exit(hlds, 0)
        yield
    finally:
        hlds.rcon("amx_ktp_prac_test_exit 0")
        for name, value in saved.items():
            if value is not None:
                hlds.rcon(f'{name} "{value}"')


@pytest.fixture()
def practice(hlds):
    with practice_session(hlds):
        yield


def test_enter_and_exit_restore_hostname_timelimit_and_cheats(hlds, practice):
    before = _snapshot(hlds)
    assert before["mp_timelimit"] == START_TIMELIMIT and before["sv_cheats"] == "0", before
    assert before["hostname"] and PRACTICE_SUFFIX not in before["hostname"], before

    _enter(hlds)
    during = _snapshot(hlds)
    assert during["hostname"] == before["hostname"] + PRACTICE_SUFFIX, (before, during)
    assert during["mp_timelimit"] == PRACTICE_TIMELIMIT, during
    assert during["sv_cheats"] == "1", during

    _exit(hlds, 0)
    after = _snapshot(hlds)
    assert after == before, f"exit did not restore the starting values: {before} -> {after}"


def test_exit_leaves_a_match_hostname_alone(hlds, practice):
    base = _cvar(hlds, "hostname")
    assert base and PRACTICE_SUFFIX not in base, base

    _enter(hlds)
    match_name = base + PENDING_SUFFIX
    hlds.rcon(f'hostname "{match_name}"')
    _exit(hlds, 0)

    after = _snapshot(hlds)
    assert after["hostname"] == match_name, (
        f"practice exit rewrote a hostname it does not own: {match_name!r} -> "
        f"{after['hostname']!r}"
    )
    # The rest of the exit still ran.
    assert after["mp_timelimit"] == START_TIMELIMIT, after
    assert after["sv_cheats"] == "0", after
