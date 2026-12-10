"""Tier-2 behaviour: KTPMatchHandler's reservations.ini and the audit-mode feed state.

0.10.200 reads `<configsdir>/reservations.ini` at every map load (`feed_url`,
`feed_secret`, `handoff_url`, `handoff_secret`). No file means the feature is
off, and a secret containing PLACEHOLDER is dropped so the shipped `.example`
can never be sent as a header. Nothing ran that parser on a real server before
this file: the KTPMatchHandler config_parse suite covers the feed decisions
through a Pawn simulator, not the .ini reader.

What this drives, on the runner's own serverfiles tree only:
  - the .ini parser, through a real `changelevel` (the file is read in
    plugin_cfg, so a map load is the only way in), read back from
    `ktp_resv_status`, `ktp_handoff_status` and the RESV/HANDOFF_CONFIG_LOAD
    log lines;
  - that neither secret is ever written to the AMXX log or echoed by rcon;
  - an active block in audit mode (`ktp_resv_mode 1`), loaded through the
    test-mode `amx_ktp_test_resv_load` feed reader.

What it does NOT reach: the pickup gate itself. `resv_gate` runs from the
`.12man`/`.scrim` chat commands, their menus, and the go-live in `cmd_ready`.
None of those is reachable from rcon for a 12man or scrim: the test-mode
setup/advance rcons bypass `cmd_ready`, and `amx_ktp_testmatch` always drives
`.ktp`, which the gate passes before it looks at any block. Proving "audit
logs RESV_WOULD_REFUSE and still allows the pickup" needs a test-mode rcon in
KTPMatchHandler that calls the gate for a given type and prints its answer.

`ktp_resv_mode` is held at 0 while a file is in place, so a fake feed_url is
never polled (a failed poll posts a stale-feed embed to the session relay that
other tests count). The loaded feed is replaced by an empty one afterwards, so
no block outlives this module.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from ._timing import scaled
from .log_tail import current_log_size, wait_for_log_event
from .test_queue_id_command_refusal import _resolve_source

MAP = "dod_anzio"
INI_NAME = "reservations.ini"
FEED_FILE = "ktp_tier2_resv_feed.txt"

# Obviously fake, and distinct enough that a substring hit in the log can only mean a leak.
FAKE_FEED_SECRET = "tier2-fake-feed-secret-NOT-REAL-q7Zx"
FAKE_HANDOFF_SECRET = "tier2-fake-handoff-secret-NOT-REAL-m4Kw"
# Port 9 is discard: nothing listens on loopback, so even an unexpected poll goes nowhere.
FAKE_FEED_URL = "http://127.0.0.1:9/tier2-fake/blocks"
FAKE_HANDOFF_URL = "http://127.0.0.1:9/tier2-fake/handoff"

_STATUS = re.compile(
    r"resv mode=(?P<mode>-?\d+) enabled=(?P<enabled>\d) configured=(?P<configured>\d) "
    r"source=(?P<source>\S+) generated=(?P<generated>-?\d+) age=(?P<age>-?\d+) "
    r"trusted=(?P<trusted>\d) blocks=(?P<blocks>\d+) ids=(?P<ids>\d+)"
)
_BLOCK = re.compile(r"resv block=(?P<mid>\S+) start=\d+ kickoff=\d+ end=\d+ active=(?P<active>\d) ids=(?P<ids>\d+)")
_HANDOFF = re.compile(r"handoff state=(?P<state>\S+) configured=(?P<configured>\d)")
_LOAD = re.compile(r"KTP_TEST_RESV_LOAD: ok=(?P<ok>\d) blocks=(?P<blocks>\d+) ids=(?P<ids>\d+)")
_CVAR = re.compile(r'"ktp_resv_mode" is "(?P<v>-?\d+)"')


@pytest.fixture(scope="module", autouse=True)
def _pinned_source_has_reservations():
    # Armed by capability: the rcons live in the include the pinned build compiles.
    inc = _resolve_source().parent / "ktp_matchhandler_resv.inc"
    if not inc.is_file() or '"amx_ktp_test_resv_load"' not in inc.read_text(encoding="utf-8", errors="replace"):
        pytest.skip(f"the pinned KTPMatchHandler has no amx_ktp_test_resv_load ({inc}); it lands in 0.10.200")


def _serverfiles() -> Path:
    p = os.environ.get("KTP_HLDS_SERVERFILES")
    if not p:
        pytest.skip("needs KTP_HLDS_SERVERFILES: the test writes the runner's own configs and data dirs")
    return Path(p).resolve()


def _configs_dir(sf: Path) -> Path:
    return sf / "dod" / "addons" / "ktpamx" / "configs"


def _data_dir(sf: Path) -> Path:
    return sf / "dod" / "addons" / "ktpamx" / "data"


def _logs_since(sf: Path, pos, started_at: float) -> str:
    """Every log byte written since `pos`, over-inclusive across rotations.

    Used for absence checks, so it errs towards reading too much: the baseline
    file's tail plus any other L*.log touched since the test started.
    """
    logs = sf / "dod" / "addons" / "ktpamx" / "logs"
    chunks = []
    for path in sorted(logs.glob("L*.log")):
        try:
            if pos.path and path.name == pos.path:
                with path.open("rb") as f:
                    f.seek(pos.size)
                    chunks.append(f.read())
            elif path.stat().st_mtime >= started_at - 1:
                chunks.append(path.read_bytes())
        except OSError:
            continue
    return b"".join(chunks).decode("utf-8", errors="replace")


def _status(hlds) -> tuple[dict, list[dict], str]:
    out = hlds.rcon("ktp_resv_status")
    m = _STATUS.search(out)
    assert m, f"no readback from ktp_resv_status: {out!r}"
    return m.groupdict(), [b.groupdict() for b in _BLOCK.finditer(out)], out


def _handoff(hlds) -> tuple[dict, str]:
    out = hlds.rcon("ktp_handoff_status")
    m = _HANDOFF.search(out)
    assert m, f"no readback from ktp_handoff_status: {out!r}"
    return m.groupdict(), out


def _reload(hlds, sf: Path, *, expect_handoff_line: bool) -> tuple[str, str | None]:
    """changelevel and return the RESV (and HANDOFF) config-load lines of the new map."""
    pos = current_log_size(sf)
    try:
        hlds.rcon(f"changelevel {MAP}")
    except Exception:
        # The reply can be lost to the map load itself; the log line below is the real check.
        pass
    resv = wait_for_log_event(sf, "RESV_CONFIG_LOAD", timeout=scaled(60.0), after_offset=pos)
    ho = None
    if expect_handoff_line:
        ho = wait_for_log_event(sf, "HANDOFF_CONFIG_LOAD", timeout=scaled(15.0), after_offset=pos)
    hlds.wait_ready(timeout=scaled(60.0), poll_interval=0.5)
    return resv, ho


@pytest.fixture(scope="module")
def ini(hlds):
    """Writes reservations.ini for one map load at a time; puts the runner back after."""
    sf = _serverfiles()
    path = _configs_dir(sf) / INI_NAME
    backup = path.with_name(INI_NAME + ".test-backup")
    original = path.read_bytes() if path.exists() else None
    if original is not None:
        backup.write_bytes(original)

    m = _CVAR.search(hlds.rcon("ktp_resv_mode"))
    mode_before = m["v"] if m else "1"
    hlds.rcon("ktp_resv_mode 0")

    def write(text: str | None) -> Path:
        if text is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(text.encode("ascii"))
        return path

    try:
        yield sf, write
    finally:
        try:
            if original is not None:
                path.write_bytes(original)
                backup.unlink(missing_ok=True)
            else:
                path.unlink(missing_ok=True)
            # Re-read the restored file so later tests see the runner's own configuration.
            _reload(hlds, sf, expect_handoff_line=original is not None)
        finally:
            hlds.rcon(f"ktp_resv_mode {mode_before}")


def test_no_file_means_the_feature_is_off(ini, hlds):
    sf, write = ini
    write(None)
    line, _ = _reload(hlds, sf, expect_handoff_line=False)
    assert "status=skip" in line and "file_not_found" in line, line

    st, _, out = _status(hlds)
    assert st["configured"] == "0", out
    ho, out = _handoff(hlds)
    assert ho["configured"] == "0", out


def test_fake_values_load_and_no_secret_reaches_the_log(ini, hlds):
    sf, write = ini
    started = time.time()
    pos = current_log_size(sf)
    write(
        "; tier2 fixture, removed after the test\n"
        f"feed_url = {FAKE_FEED_URL}/\n"
        f"feed_secret = {FAKE_FEED_SECRET}\n"
        f"HANDOFF_URL={FAKE_HANDOFF_URL}\n"
        f"handoff_secret={FAKE_HANDOFF_SECRET}\n"
    )
    resv, ho = _reload(hlds, sf, expect_handoff_line=True)

    assert "status=ok" in resv and "url_set=yes" in resv and "secret_set=yes" in resv, resv
    assert "url_set=yes" in ho and "secret_set=yes" in ho, ho

    st, _, out = _status(hlds)
    assert st["configured"] == "1", out
    assert st["mode"] == "0", f"the feed must not be polled during this test: {out}"
    h, hout = _handoff(hlds)
    assert h["configured"] == "1", hout

    logged = _logs_since(sf, pos, started)
    # Control: the window really holds this load, so an absence below means something.
    assert "event=RESV_CONFIG_LOAD status=ok" in logged
    for secret in (FAKE_FEED_SECRET, FAKE_HANDOFF_SECRET):
        assert secret not in logged, "a reservations secret was written to the AMXX log"
        assert secret not in out and secret not in hout, "a reservations secret was echoed by rcon"


@pytest.mark.parametrize("placeholder", ["__PLACEHOLDER__", "my-placeholder-value"])
def test_a_placeholder_secret_is_dropped(ini, hlds, placeholder):
    sf, write = ini
    write(
        f"feed_url={FAKE_FEED_URL}\n"
        f"feed_secret={placeholder}\n"
        f"handoff_url={FAKE_HANDOFF_URL}\n"
        f"handoff_secret={placeholder}\n"
    )
    resv, ho = _reload(hlds, sf, expect_handoff_line=True)

    # The URL still loads; only the secret is dropped, which is what turns the feature off.
    assert "url_set=yes" in resv and "secret_set=no" in resv, resv
    assert "url_set=yes" in ho and "secret_set=no" in ho, ho
    st, _, out = _status(hlds)
    assert st["configured"] == "0", out
    h, hout = _handoff(hlds)
    assert h["configured"] == "0", hout


@pytest.fixture()
def feed(hlds):
    """Writes a feed body into the data dir and loads it with the test-mode reader."""
    sf = _serverfiles()
    path = _data_dir(sf) / FEED_FILE
    m = _CVAR.search(hlds.rcon("ktp_resv_mode"))
    mode_before = m["v"] if m else "1"

    def load(body: str) -> dict:
        path.write_bytes(body.encode("ascii"))
        out = hlds.rcon(f"amx_ktp_test_resv_load {FEED_FILE}")
        m = _LOAD.search(out)
        assert m, f"no readback from amx_ktp_test_resv_load (test-mode build not loaded?): {out!r}"
        return m.groupdict()

    try:
        yield load
    finally:
        # An empty, whole body clears every block, so nothing here reaches a later test.
        try:
            load(f"KTPBLOCKS 1\ngenerated {int(time.time())}\nend\n")
        finally:
            hlds.rcon("amx_ktp_test_resv_now 0")
            hlds.rcon(f"ktp_resv_mode {mode_before}")
            path.unlink(missing_ok=True)


def test_an_active_block_is_held_in_audit_mode(feed, hlds):
    now = int(time.time())
    hlds.rcon("ktp_resv_mode 1")
    hlds.rcon(f"amx_ktp_test_resv_now {now}")
    body = (
        "KTPBLOCKS 1\n"
        f"generated {now - 30}\n"
        "server tier2\n"
        f"block tier2-m1 {now - 600} {now + 2400} {now + 6000}\n"
        "label tier2-m1 7:00 PM|8:00 PM|9:00 PM|Tier2 A vs Tier2 B\n"
        "ids tier2-m1 0:11111 1:22222\n"
        "end\n"
    )
    assert feed(body) == {"ok": "1", "blocks": "1", "ids": "2"}

    st, blocks, out = _status(hlds)
    assert st["mode"] == "1" and st["enabled"] == "1" and st["trusted"] == "1", out
    assert st["source"] == "test", out
    assert blocks == [{"mid": "tier2-m1", "active": "1", "ids": "2"}], out


def test_a_truncated_feed_keeps_the_last_good_list(feed, hlds):
    now = int(time.time())
    hlds.rcon(f"amx_ktp_test_resv_now {now}")
    good = f"KTPBLOCKS 1\ngenerated {now}\nblock tier2-m2 {now - 60} {now + 60} {now + 120}\nend\n"
    assert feed(good)["ok"] == "1"
    # No `end` line: a cut-off body must never read as "nothing reserved".
    truncated = f"KTPBLOCKS 1\ngenerated {now}\n"
    assert feed(truncated) == {"ok": "0", "blocks": "1", "ids": "0"}
    _, blocks, out = _status(hlds)
    assert [b["mid"] for b in blocks] == ["tier2-m2"], out
