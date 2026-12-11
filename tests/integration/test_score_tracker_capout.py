"""KTPScoreTracker timelimit capout recovery: the Final Scores logevent path.

Capout recovery is the one KTPScoreTracker path that changes a final score, and
it hangs off `register_logevent` for DoD's `Final Scores: Allies: %d   Axis: %d`
line (format read from dod_i386.so). Before 1.1.7 that registration could never
fire: argsnum 0 is rejected by KTPAMXX's registerLogEvent, and `0=Final Scores`
is an exact compare against a line that parses as one whole-line argument.
Nothing logged an error. A passing run of this file is the proof the operator
asked for before the plugin is enabled anywhere.

The test-mode build's `amx_ktp_score_test_capout <team> <mode>` sets every CP to
the team, arms the state a real last-flag capture leaves, then emits the Final
Scores line through the engine log -- so the plugin's registered filter, not a
direct call, decides whether `logevent_final_scores` runs. Its reply is

    KTP_SCORE_TEST: mode=<m> team=<t> cps=<n> bonus=<b> before=<s> after=<s> done=<0|1>

with the team score read before and after the line was logged.

Three cases:
    award        -- recovery adds exactly the bonus, once.
    engine       -- the bonus is already in the score since the last flip; skip.
    nogamerules  -- gamerules forced unavailable; skip before deciding anything.

A fourth case lets a real mp_timelimit expire with no match running. KTPAMXX
drops every logevent once the game DLL's first pfnChangeLevel latches the map
change, so the handler's entry line (1.1.8+) must land before KTPMatchHandler's
PFN_CHANGELEVEL_FIRED, both read from the same log in write order. Not covered:
a capout inside the last two seconds (needs players), and a live match.

Environment:
    - KTPScoreTracker.amxx TEST-MODE build (1.1.7+, KTP_TEST_MODE=1), staged with
      scripts/stage-runner.py and listed in the runner's plugins.ini.
    - Until that is done the file SKIPS. Once the stage manifest records the
      plugin, a missing or production build FAILS instead, so a staged build
      that never loads cannot hide as a skip.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from . import _stage_manifest
from ._timing import WITNESS_TIMEOUT
from ._timing import scaled
from .log_tail import LogPosition, _logs_dir, current_log_size, wait_for_log_substring

PLUGIN = "KTPScoreTracker.amxx"
DISPLAY_NAME = "KTP Score Tracker"

FLOOR = "1.1.7"
# A manifest entry older than FLOOR predates the test hook (1.1.5 was staged in
# August and never loaded), so it neither pins the version nor counts as staged.
_MANIFEST_VERSION = _stage_manifest.expected_version(
    PLUGIN, "KTP_EXPECTED_SCORETRACKER_VERSION", FLOOR
)
_STALE_ENTRY = _stage_manifest.as_tuple(_MANIFEST_VERSION) < _stage_manifest.as_tuple(FLOOR)
EXPECTED_KTPSCORETRACKER_VERSION = FLOOR if _STALE_ENTRY else _MANIFEST_VERSION

HANDLER_LINE_FLOOR = "1.1.8"
BOOT_MAP = "dod_anzio"

ALLIES, AXIS = 1, 2
TEST_BONUS = 7
BONUS_CVARS = ("mp_clan_scoring_bonus_allies", "mp_clan_scoring_bonus_axis")

_REPLY_RE = re.compile(
    r"KTP_SCORE_TEST: mode=(?P<mode>\w+) team=(?P<team>\d+) cps=(?P<cps>\d+) "
    r"bonus=(?P<bonus>-?\d+) before=(?P<before>-?\d+) after=(?P<after>-?\d+) "
    r"done=(?P<done>\d)"
)
_CVAR_RE = r'"{name}" is "(?P<v>[^"]*)"'


def _serverfiles() -> Path | None:
    p = os.environ.get("KTP_HLDS_SERVERFILES")
    return Path(p).resolve() if p else None


def _cvar(hlds, name: str) -> str | None:
    m = re.search(_CVAR_RE.format(name=re.escape(name)), hlds.rcon(name))
    return m.group("v") if m else None


@pytest.fixture()
def score_tracker(hlds):
    """Skip unless the test-mode ScoreTracker is loaded; fail if it was staged
    but is not answering. Pins the bonus cvars and undoes the capout after."""
    staged = _stage_manifest.staged_md5(PLUGIN) is not None and not _STALE_ENTRY
    versions = hlds.rcon("amx_ktp_versions")
    loaded = re.search(rf"{DISPLAY_NAME}\s+(\S+)", versions)
    probe = hlds.rcon("amx_ktp_score_test_reset") if loaded else ""

    if "KTP_SCORE_TEST: reset" not in probe:
        if not loaded:
            why = f"{DISPLAY_NAME} is not loaded (not in the runner's plugins.ini)"
        else:
            why = (f"{DISPLAY_NAME} {loaded.group(1)} is loaded but has no "
                   f"amx_ktp_score_test_* rcons (not a KTP_TEST_MODE build)")
        if staged:
            pytest.fail(f"{PLUGIN} is in the stage manifest but {why}. Check plugins.ini "
                        f"on the runner, or restage the test-mode build.", pytrace=False)
        pytest.skip(f"{why}. OWED: stage the KTP_TEST_MODE KTPScoreTracker build "
                    f"(1.1.7+) with scripts/stage-runner.py and add it to plugins.ini.")

    saved = {name: _cvar(hlds, name) for name in BONUS_CVARS}
    for name in BONUS_CVARS:
        hlds.rcon(f"{name} {TEST_BONUS}")
    try:
        yield loaded.group(1)
    finally:
        hlds.rcon("amx_ktp_score_test_reset")
        for name, value in saved.items():
            if value is not None:
                hlds.rcon(f"{name} {value}")


def _capout(hlds, team: int, mode: str) -> dict:
    reply = hlds.rcon(f"amx_ktp_score_test_capout {team} {mode}")
    m = _REPLY_RE.search(reply)
    assert m, f"no KTP_SCORE_TEST reply for {mode} (ERROR lines name the reason):\n{reply}"
    out = {k: (v if k == "mode" else int(v)) for k, v in m.groupdict().items()}
    assert out["mode"] == mode and out["team"] == team, out
    assert out["cps"] >= 1, f"no control points cached on this map: {out}"
    assert out["bonus"] == TEST_BONUS, f"bonus cvar did not take: {out}"
    return out


def _expect_log(sf: Path | None, baseline, substring: str) -> str | None:
    if sf is None:
        return None
    return wait_for_log_substring(sf, substring, timeout=WITNESS_TIMEOUT, after_offset=baseline)


def test_score_tracker_test_build_version_pin(hlds, score_tracker):
    assert score_tracker == EXPECTED_KTPSCORETRACKER_VERSION, (
        f"KTPScoreTracker version drift: expected {EXPECTED_KTPSCORETRACKER_VERSION} "
        f"(from {_stage_manifest.source()}), got {score_tracker}. Restage the test-mode "
        f"build on the runner."
    )


def test_capout_awarded_through_final_scores_logevent(hlds, score_tracker):
    """The bonus lands exactly once, and only because the logevent fired."""
    sf = _serverfiles()
    baseline = current_log_size(sf) if sf else None

    out = _capout(hlds, ALLIES, "award")

    assert out["after"] - out["before"] == TEST_BONUS, (
        f"Final Scores did not award the capout bonus. If after == before and "
        f"done=0, logevent_final_scores never ran -- the register_logevent filter "
        f"does not match the line: {out}"
    )
    assert out["done"] == 1, out
    line = _expect_log(sf, baseline, f"Capout recovery awarded: Allies +{TEST_BONUS}")
    if line is not None:
        assert f"{out['before']} -> {out['after']}" in line, line


def test_capout_skipped_when_engine_already_awarded(hlds, score_tracker):
    """The score already rose by the bonus since the last flip: no second award."""
    sf = _serverfiles()
    baseline = current_log_size(sf) if sf else None

    out = _capout(hlds, AXIS, "engine")

    assert out["after"] == out["before"], f"bonus awarded twice: {out}"
    assert out["done"] == 0, out
    _expect_log(sf, baseline, "engine handled it")


def test_capout_skipped_when_gamerules_unavailable(hlds, score_tracker):
    """Without gamerules the handler bails before reading or writing a score."""
    sf = _serverfiles()
    baseline = current_log_size(sf) if sf else None

    out = _capout(hlds, ALLIES, "nogamerules")

    assert out["after"] == out["before"], f"score changed with gamerules unavailable: {out}"
    assert out["done"] == 0, out
    _expect_log(sf, baseline, "Capout check skipped: gamerules unavailable at intermission")


def _lines_since(sf: Path, baseline: LogPosition) -> list[str]:
    """Every ktpamx log line written after `baseline`, across per-map rotation, in order."""
    logs = sorted(_logs_dir(sf).glob("L*.log"), key=lambda p: p.stat().st_mtime)
    out: list[str] = []
    started = baseline.path is None
    for path in logs:
        start = 0
        if not started:
            if path.name != baseline.path:
                continue
            started, start = True, baseline.size
        with path.open("rb") as fh:
            fh.seek(start)
            out.extend(fh.read().decode("utf-8", errors="replace").splitlines())
    return out


def _engine_log_sizes(sf: Path) -> dict[str, int]:
    return {p.name: p.stat().st_size for p in (sf / "dod" / "logs").glob("L*.log")}


def _engine_log_has(sf: Path, before: dict[str, int], needle: str) -> bool | None:
    """Whether the game's own log gained `needle` since `before`; None if there is no log."""
    logs = list((sf / "dod" / "logs").glob("L*.log"))
    if not logs:
        return None
    for p in logs:
        with p.open("rb") as fh:
            fh.seek(before.get(p.name, 0))
            if needle in fh.read().decode("utf-8", errors="replace"):
                return True
    return False


def _restore_timelimit(hlds, saved: str | None) -> None:
    try:
        hlds.rcon(f"mp_timelimit {saved if saved is not None else 999}")
    except Exception:
        pass  # a map load can swallow it; the caller retries once rcon answers


def test_real_timelimit_final_scores_reaches_handler_before_changelevel(hlds, score_tracker):
    """A real timelimit: the game DLL's own Final Scores must reach the handler before
    the first pfnChangeLevel, or capout recovery can never run in a match."""
    if _stage_manifest.as_tuple(score_tracker) < _stage_manifest.as_tuple(HANDLER_LINE_FLOOR):
        pytest.skip(f"runner KTPScoreTracker is {score_tracker}; the ST_CAPOUT_HANDLER entry "
                    f"line needs {HANDLER_LINE_FLOOR}+. OWED: stage the test-mode build.")
    sf = _serverfiles()
    if sf is None:
        pytest.skip("needs KTP_HLDS_SERVERFILES to read the plugin log")

    saved = _cvar(hlds, "mp_timelimit")
    baseline = current_log_size(sf)
    engine_before = _engine_log_sizes(sf)
    hlds.rcon("mp_timelimit 0.05")
    try:
        wait_for_log_substring(sf, "event=PFN_CHANGELEVEL_FIRED", timeout=scaled(90.0),
                               after_offset=baseline)
    except TimeoutError:
        pytest.fail("mp_timelimit expired but the game DLL never called pfnChangeLevel "
                    "within the timeout: no intermission on an empty server?", pytrace=False)
    finally:
        # Restore before the next map loads, or it ends at once as well.
        _restore_timelimit(hlds, saved)

    lines = _lines_since(sf, baseline)
    fired = next(i for i, l in enumerate(lines) if "event=PFN_CHANGELEVEL_FIRED" in l)
    handler = [i for i, l in enumerate(lines) if "ST_CAPOUT_HANDLER" in l]
    in_dll_log = _engine_log_has(sf, engine_before, "Final Scores")
    evidence = "\n".join(l for l in lines[: fired + 3]
                         if "ST_CAPOUT" in l or "PFN_CHANGELEVEL" in l)

    try:
        assert handler, (
            f"Final Scores never reached logevent_final_scores before the map change "
            f"(engine log has Final Scores: {in_dll_log}). If True, the game DLL logs it "
            f"after the changelevel latch and capout recovery cannot run in a real match.\n"
            f"{evidence}")
        assert handler[0] < fired, (
            f"the first ST_CAPOUT_HANDLER came after PFN_CHANGELEVEL_FIRED, so KTPMatchHandler "
            f"has already read the scores when recovery runs:\n{evidence}")
        decision = next((l for l in lines[handler[0]:fired] if "ST_CAPOUT_DECISION" in l), "")
        assert "reason=not_live" in decision, (
            f"no match was running, so the handler must skip as not_live:\n{evidence}")
    finally:
        hlds.wait_ready(timeout=scaled(60.0), poll_interval=0.5)
        _restore_timelimit(hlds, saved)
        hlds.rcon(f"changelevel {BOOT_MAP}")
        time.sleep(2)
        hlds.wait_ready(timeout=scaled(60.0), poll_interval=0.5)
