"""Tier-2 behaviour: the reservation pickup gate, driven against a fake feed.

`resv_gate` is what the `.12man` / `.scrim` command and menu call before they
start anything. The test-mode rcon `amx_ktp_test_resv_gate <12man|scrim>`
calls that same function and prints its answer, so these tests exercise the
real decision, its log lines and the audit-mode admin post. The fake feed is
loaded with `amx_ktp_test_resv_load` and the gate's clock is pinned with
`amx_ktp_test_resv_now`; nothing here reaches the site.

Proves, on the runner only:
  - an active block refuses a 12man and a scrim with no booked player
    (enforce mode, `RESV_REFUSED`);
  - the same block, once its end has passed, allows them; the window is
    half-open, so the last second inside still refuses and `end` itself allows;
  - audit mode logs `RESV_WOULD_REFUSE`, posts the admin notice, and allows.

Not covered: the go-live gate in `cmd_ready` (its refusal tears down a
pending match this harness never builds), and a scrim let in by a booked
player (needs a client with a real SteamID on Allies or Axis).
"""
from __future__ import annotations

import re
import time

import pytest

from ._timing import scaled
from .conftest import DISCORD_CHANNELS
from .log_tail import current_log_size, wait_for_log_event
from .test_queue_id_command_refusal import _resolve_source
from .test_reservations_config import _LOAD, _CVAR, _data_dir, _logs_since, _serverfiles, _status

FEED_FILE = "ktp_tier2_resv_gate_feed.txt"
_GATE = re.compile(
    r"KTP_TEST_RESV_GATE: allowed=(?P<allowed>\d) type=(?P<type>\S+) phase=(?P<phase>\S+) "
    r"mode=(?P<mode>\d) now=(?P<now>-?\d+)"
)


@pytest.fixture(scope="module", autouse=True)
def _pinned_source_has_the_gate_hook():
    inc = _resolve_source().parent / "ktp_matchhandler_resv.inc"
    if not inc.is_file() or '"amx_ktp_test_resv_gate"' not in inc.read_text(encoding="utf-8", errors="replace"):
        pytest.skip(f"the pinned KTPMatchHandler has no amx_ktp_test_resv_gate ({inc})")


@pytest.fixture()
def resv(hlds):
    """Loads a fake feed, pins the gate's clock and mode, and clears all of it afterwards."""
    sf = _serverfiles()
    path = _data_dir(sf) / FEED_FILE
    m = _CVAR.search(hlds.rcon("ktp_resv_mode"))
    mode_before = m["v"] if m else "0"

    st, _, out = _status(hlds)
    if st["configured"] == "1":
        # A live reservations.ini would poll and could swap the list mid-test.
        pytest.skip(f"the runner has its own reservations.ini configured: {out}")

    def load(body: str) -> None:
        path.write_bytes(body.encode("ascii"))
        out = hlds.rcon(f"amx_ktp_test_resv_load {FEED_FILE}")
        m = _LOAD.search(out)
        assert m, f"no readback from amx_ktp_test_resv_load (test-mode build not loaded?): {out!r}"
        assert m["ok"] == "1", out

    def gate(type_: str, *, now: int, mode: int) -> dict:
        hlds.rcon(f"ktp_resv_mode {mode}")
        hlds.rcon(f"amx_ktp_test_resv_now {now}")
        out = hlds.rcon(f"amx_ktp_test_resv_gate {type_}")
        m = _GATE.search(out)
        assert m, f"no readback from amx_ktp_test_resv_gate: {out!r}"
        g = m.groupdict()
        # Control: the gate ran with the clock and mode this test set, not the runner's.
        assert g["now"] == str(now) and g["mode"] == str(mode), out
        return g

    try:
        yield sf, load, gate
    finally:
        try:
            load(f"KTPBLOCKS 1\ngenerated {int(time.time())}\nend\n")
        finally:
            hlds.rcon("amx_ktp_test_resv_now 0")
            hlds.rcon(f"ktp_resv_mode {mode_before}")
            path.unlink(missing_ok=True)


def _feed(mid: str, now: int, start: int, kick: int, end: int) -> str:
    return (
        "KTPBLOCKS 1\n"
        f"generated {now - 30}\n"
        "server tier2\n"
        f"block {mid} {start} {kick} {end}\n"
        f"label {mid} 7:00 PM|8:00 PM|9:00 PM|Tier2 A vs Tier2 B\n"
        f"ids {mid} 0:11111 1:22222\n"
        "end\n"
    )


def _mid(tag: str) -> str:
    # Unique per run: the audit post is debounced per match id and type for ten minutes.
    return f"tier2-{tag}-{int(time.time())}"


def test_a_reserved_window_blocks_a_pickup(resv):
    sf, load, gate = resv
    now = int(time.time())
    mid = _mid("block")
    load(_feed(mid, now, now - 600, now + 2400, now + 6000))

    for type_ in ("12man", "scrim"):
        pos = current_log_size(sf)
        g = gate(type_, now=now, mode=2)
        assert g["allowed"] == "0", f"{type_} started inside an active block: {g}"
        line = wait_for_log_event(sf, "RESV_REFUSED", timeout=scaled(5.0), after_offset=pos)
        assert f"type={type_}" in line and "phase=command" in line and f"match_id={mid}" in line, line


def test_an_expired_reservation_allows_a_pickup(resv):
    sf, load, gate = resv
    now = int(time.time())
    mid = _mid("expired")
    end = now - 60
    load(_feed(mid, now, now - 7200, now - 3600, end))

    # Control: the same feed refuses while its block is still running, so an
    # allow below is the window ending, not a feed the gate never read.
    assert gate("12man", now=end - 1, mode=2)["allowed"] == "0"

    started = time.time()
    pos = current_log_size(sf)
    for type_ in ("12man", "scrim"):
        for t in (end, now):
            g = gate(type_, now=t, mode=2)
            assert g["allowed"] == "1", f"{type_} refused at {t}, block ended at {end}: {g}"
    logged = _logs_since(sf, pos, started)
    assert f"match_id={mid}" not in logged, "an expired block still reached the gate's log"


def test_audit_mode_logs_but_allows(resv, discord_relay):
    sf, load, gate = resv
    now = int(time.time())
    mid = _mid("audit")
    load(_feed(mid, now, now - 600, now + 2400, now + 6000))
    discord_relay.reset()

    started = time.time()
    pos = current_log_size(sf)
    g = gate("12man", now=now, mode=1)
    assert g["allowed"] == "1", f"audit mode refused a 12man: {g}"
    line = wait_for_log_event(sf, "RESV_WOULD_REFUSE", timeout=scaled(5.0), after_offset=pos)
    assert "type=12man" in line and "phase=command" in line and f"match_id={mid}" in line, line

    deadline = time.monotonic() + scaled(10.0)
    posts = []
    while time.monotonic() < deadline:
        posts = [p for p in discord_relay.received
                 if any("would refuse" in str(e.get("title", "")) for e in p.embeds)]
        if posts:
            break
        time.sleep(0.2)
    assert len(posts) == 1, f"expected one audit notice, got {[p.raw_body for p in discord_relay.received]}"
    assert posts[0].channel_id == DISCORD_CHANNELS["default"], posts[0].channel_id
    assert mid in str(posts[0].embeds), posts[0].embeds

    logged = _logs_since(sf, pos, started)
    assert "event=RESV_REFUSED" not in logged, "audit mode wrote a real refusal"
