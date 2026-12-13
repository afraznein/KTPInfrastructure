"""A live 2nd half reloaded by `map` is finalized from the saved score base (KTPMatchHandler 0.10.201+).

The `map` command reaches neither changelevel hook, so a 2nd half that is live when
it runs is closed on the next map load by `finalize_completed_second_half`, from
localinfo alone. `_ktp_h2` is the saved scoreboard; it carries the 1st half only
where the restore took, and `_ktp_h2b` records how much that was. Before 0.10.201
the finalize read `_ktp_h2` as the grand total, which dropped the 1st half whenever
the restore had not landed.

Both cases drive the state with `amx_ktp_test_setstate` (which writes `_ktp_live`,
`_ktp_mode`, `_ktp_h1`, `_ktp_h2` and, from 0.10.201, `_ktp_h2b`), then reload the
match's own map with `map` and read the KTP log:

  - with the base saved, the finalize reports 1st half + (scoreboard - base);
  - with `_ktp_h2b` removed by the engine `localinfo` command, it refuses: it logs
    SECOND_HALF_FINALIZE_REFUSED, closes HLStatsX with status "score_unverified" and
    reports no MATCH_END score.

The runner mirrors the live fleet, so these skip until a 0.10.201+ test-mode build
is staged on it.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from . import _stage_manifest
from ._timing import scaled
from .log_tail import current_log_size, wait_for_log_substring
from .match_flow import MatchDriver, MatchType

_MIN = "0.10.201"
_STAGED = _stage_manifest.expected_version(
    "KTPMatchHandler.amxx", "KTP_EXPECTED_MATCHHANDLER_VERSION", "0.10.147"
)
pytestmark = pytest.mark.skipif(
    _stage_manifest.as_tuple(_STAGED) < _stage_manifest.as_tuple(_MIN),
    reason=(f"_ktp_h2b needs KTPMatchHandler >= {_MIN}; "
            f"runner holds {_STAGED} (pin from {_stage_manifest.source()})"),
)

# Four distinct numbers, so a swapped or base-less derivation cannot match by accident.
ALLIES, AXIS, H1_TEAM1, H1_TEAM2 = 8, 5, 3, 2
MAP = "dod_anzio"


def _serverfiles() -> Path:
    p = os.environ.get("KTP_HLDS_SERVERFILES")
    if not p:
        pytest.skip("test requires KTP_HLDS_SERVERFILES for L*.log read")
    return Path(p).resolve()


@pytest.fixture()
def live_h2(hlds):
    driver = MatchDriver(hlds)
    # The map is passed so the 1st-half save writes `_ktp_map`; the test-mode setup
    # leaves g_matchMap empty otherwise, and the reload below needs it.
    driver.setup_match(MatchType.COMPETITIVE, map_name=MAP)
    driver.advance_pending()
    driver.advance_live(half=1)
    driver.end_first_half(score_team1=H1_TEAM1, score_team2=H1_TEAM2)
    driver.advance_live(half=2)
    assert driver.setstate(half=2, allies=ALLIES, axis=AXIS,
                           h1_team1=H1_TEAM1, h1_team2=H1_TEAM2).accepted
    yield driver
    driver.reset()


def _engine_log_sizes(sf: Path) -> dict[str, int]:
    return {p.name: p.stat().st_size for p in (sf / "dod" / "logs").glob("L*.log")}


def _wait_engine_log(sf: Path, before: dict[str, int], needle: str, timeout: float) -> str:
    """The first game-log line holding `needle` written after `before`; a new map opens a new file."""
    deadline = time.monotonic() + timeout
    while True:
        for p in sorted((sf / "dod" / "logs").glob("L*.log")):
            with p.open("rb") as fh:
                fh.seek(before.get(p.name, 0))
                for text in fh.read().decode("utf-8", errors="replace").splitlines():
                    if needle in text:
                        return text
        if time.monotonic() >= deadline:
            have = sorted(p.name for p in (sf / "dod" / "logs").glob("L*.log"))
            raise TimeoutError(f"{needle!r} not in {sf / 'dod' / 'logs'}/L*.log within "
                               f"{timeout}s (files: {have or 'none, so game logging is off'})")
        time.sleep(0.5)


def _reload_match_map(hlds, driver):
    match_map = driver.get_localinfo("_ktp_map")
    assert match_map, "setstate did not persist _ktp_map, so the reload cannot reach the finalize"
    assert driver.get_localinfo("_ktp_h2") == f"{ALLIES},{AXIS}"
    sf = _serverfiles()
    pos = current_log_size(sf)
    hlds.rcon(f"map {match_map}")
    hlds.wait_ready(timeout=scaled(60.0), poll_interval=0.5)
    return sf, pos


def test_reload_finalizes_from_the_saved_base(hlds, live_h2):
    base = live_h2.get_localinfo("_ktp_h2b")
    # A direct scoreboard write sets the base; a deferred one leaves 0 until a restore verifies.
    assert base in (f"{H1_TEAM2},{H1_TEAM1}", "0,0"), f"_ktp_h2b not written by setstate: {base!r}"
    base_allies, base_axis = (int(x) for x in base.split(","))
    team1 = H1_TEAM1 + (AXIS - base_axis)
    team2 = H1_TEAM2 + (ALLIES - base_allies)

    sf, pos = _reload_match_map(hlds, live_h2)

    line = wait_for_log_substring(sf, "event=SECOND_HALF_FINALIZE match_id=",
                                  after_offset=pos, timeout=scaled(60.0))
    assert f"base={base_allies},{base_axis}" in line, line
    assert f"total={team1}-{team2}" in line, (
        f"expected total={team1}-{team2} (1st half + scoreboard - base); got {line!r}"
    )
    wait_for_log_substring(sf, "event=MATCH_END match_id=", after_offset=pos, timeout=scaled(10.0))
    assert live_h2.get_localinfo("_ktp_h2b") == "", "_ktp_h2b outlived the finalized match"


def test_reload_without_a_saved_base_refuses_a_result(hlds, live_h2):
    assert live_h2.get_localinfo("_ktp_h2b"), "positive control: setstate did not write _ktp_h2b"
    hlds.rcon('localinfo _ktp_h2b ""')
    assert live_h2.get_localinfo("_ktp_h2b") == "", "the engine localinfo command did not remove _ktp_h2b"

    engine_before = _engine_log_sizes(_serverfiles())
    sf, pos = _reload_match_map(hlds, live_h2)

    line = wait_for_log_substring(sf, "event=SECOND_HALF_FINALIZE_REFUSED",
                                  after_offset=pos, timeout=scaled(60.0))
    assert "reason=reg_base_missing" in line and f"h2_dodx={ALLIES}-{AXIS}" in line, line
    match_id = line.split("match_id=", 1)[1].split()[0]
    # The teardown logs this only after its empty-id return, so it proves the close ran with this id.
    flush = wait_for_log_substring(sf, "event=STATS_FLUSH type=finalize_2nd_half ",
                                   after_offset=pos, timeout=scaled(10.0))
    assert f"match_id={match_id}" in flush, flush
    # KTP_MATCH_END goes out through log_message, so it is in the game log HLStatsX reads, not the plugin log.
    end = _wait_engine_log(sf, engine_before, f'KTP_MATCH_END (matchid "{match_id}")',
                           timeout=scaled(10.0))
    assert end.endswith('(status "score_unverified")'), end
    with pytest.raises(TimeoutError):
        wait_for_log_substring(sf, "event=MATCH_END match_id=", after_offset=pos, timeout=2.0)
    assert live_h2.get_localinfo("_ktp_live") == "", "match context survived the refused finalize"
