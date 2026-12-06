"""KTPFileChecker: a sound entry is checked only when it is written bare.

The engine adds a precached sound to the map's resource list under its bare
name (`player/headshot1.wav`) and matches consistency-list entries against those
names; `sound/` is added only to open the file. So a `sound/player/...` entry
matches no resource and the client is never asked about it. The fleet list was
written that way, which left every sound unchecked (KTPFileChecker 2.11,
`afraznein/KTPFileChecker`#14, rewrote the template bare).

What Tier 2 can prove is the server half. FileChecker 2.11+ logs, once per map,
`Coverage on <map>: N listed, M enforced`, counting the listed files the engine
added as resources (RH_SV_AddResource). The case loads the same sounds twice,
prefixed and then bare, each time beside one player model as a control:

    prefixed:  M == 1   (only the model; the hook is observing, the sounds match nothing)
    bare:      M >= 2   (at least one of those sounds is a resource on this map)

What it cannot prove is the client half -- a modified sound producing one
inconsistent_file and one audit embed. That needs a real client sending file
hashes, and Tier 2 has none (bots do not take part in consistency checks). That
half stays a manual check on a test instance.

Gates, each a SKIP that names what it found:
    - KTP_HLDS_SERVERFILES is set (the case writes ktp_file.ini and reads the log);
    - KTP File Checker is loaded and is 2.11 or later (the coverage line);
    - the coverage line has a count (the runner's ReAPI has RH_SV_AddResource).

The runner's own ktp_file.ini is restored byte for byte, and the map reloaded
so the plugin rereads it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from . import _stage_manifest
from ._timing import scaled
from .log_tail import current_log_size, wait_for_log_substring

DISPLAY_NAME = "KTP File Checker"
FLOOR = "2.11"
MAP = "dod_anzio"

MODEL_CONTROL = "models/player/us-inf/us-inf.mdl"
# Player sounds the game precaches for everyone; any one of them being a resource is enough.
SOUNDS = (
    "player/headshot1.wav",
    "player/damage1.wav",
    "player/jump.wav",
    "player/jumplanding.wav",
    "player/pl_dirt1.wav",
)

_COVERAGE = re.compile(r"Coverage on (?P<map>\S+): (?P<listed>\d+) listed, (?P<rest>.*)$")
_ENFORCED = re.compile(r"^(?P<enforced>\d+) enforced")


def _serverfiles() -> Path:
    p = os.environ.get("KTP_HLDS_SERVERFILES")
    if not p:
        pytest.skip("test requires KTP_HLDS_SERVERFILES to write ktp_file.ini and read L*.log")
    return Path(p).resolve()


def _ini_path(sf: Path) -> Path:
    return sf / "dod" / "addons" / "ktpamx" / "configs" / "ktp_file.ini"


def _list(entries) -> bytes:
    return ("// Tier 2 test list, restored after the case\n" + "\n".join(entries) + "\n").encode()


def _load(hlds, sf: Path, ini: Path, body: bytes) -> tuple[int, int | None, str]:
    """Write the list, reload the map, return (listed, enforced or None, coverage line)."""
    ini.write_bytes(body)
    baseline = current_log_size(sf)
    hlds.rcon(f"changelevel {MAP}")
    line = wait_for_log_substring(sf, f"Coverage on {MAP}:", timeout=scaled(60.0),
                                  after_offset=baseline)
    m = _COVERAGE.search(line)
    assert m, f"unparsed coverage line: {line!r}"
    enforced = _ENFORCED.match(m["rest"])
    return int(m["listed"]), (int(enforced["enforced"]) if enforced else None), line


def test_bare_sound_entries_are_enforced_and_prefixed_ones_are_not(hlds):
    sf = _serverfiles()
    m = re.search(rf"{DISPLAY_NAME}\s+(\S+)", hlds.rcon("amx_ktp_versions"))
    if not m:
        pytest.skip(f"{DISPLAY_NAME} is not loaded on the runner.")
    version = m.group(1)
    if _stage_manifest.as_tuple(version) < _stage_manifest.as_tuple(FLOOR):
        pytest.skip(f"{DISPLAY_NAME} {version} predates the per-map coverage line ({FLOOR}). "
                    f"OWED: KTPFileChecker 2.11+ on the runner (it mirrors the fleet's build).")

    ini = _ini_path(sf)
    original = ini.read_bytes() if ini.exists() else None
    try:
        prefixed = [MODEL_CONTROL] + [f"sound/{s}" for s in SOUNDS]
        listed, enforced, line = _load(hlds, sf, ini, _list(prefixed))
        if enforced is None:
            pytest.skip(f"the runner's ReAPI does not expose RH_SV_AddResource, so the "
                        f"enforced count is unknown: {line!r}")
        assert listed == len(prefixed), line
        assert enforced == 1, (
            f"with sound/ entries only the model control should be enforced: {line!r}")

        bare = [MODEL_CONTROL] + list(SOUNDS)
        listed, enforced, line = _load(hlds, sf, ini, _list(bare))
        assert listed == len(bare), line
        assert enforced is not None and enforced >= 2, (
            f"no bare sound entry matched a resource on {MAP}: {line!r}")
    finally:
        if original is None:
            ini.unlink(missing_ok=True)
        else:
            ini.write_bytes(original)
        baseline = current_log_size(sf)
        hlds.rcon(f"changelevel {MAP}")
        try:
            wait_for_log_substring(sf, f"Coverage on {MAP}:", timeout=scaled(60.0),
                                   after_offset=baseline)
        except TimeoutError:
            pass  # the next test's reset waits for the server anyway
