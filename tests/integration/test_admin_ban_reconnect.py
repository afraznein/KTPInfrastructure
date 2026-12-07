"""KTPAdminAudit: an id banned in-game is refused when it comes back.

KTP-ReHLDS refuses `banid`/`removeid`, so from 2.10.0 the plugin enforces admin
bans itself: `.ban` records the id in a table that `ac_check_join` reads at
`client_authorized` and `client_putinserver` (`afraznein/KTPAdminAudit`#13).
Before that an in-game ban was only a kick, and nothing anywhere checked that a
ban keeps anyone out.

What this suite cannot do is the obvious thing. There is no client with a
SteamID here: DoD has no bot AI, a fake client authorizes as `BOT`, and the join
check skips bots by design. So the reconnect is driven through test-mode hooks
that run the plugin's own paths for an id with no player behind it:

    amx_ktp_audit_test_ban <steamid> <minutes>
        the record and table half of `.ban` (0 = permanent)
        -> "KTP_AUDIT_TEST: ban sid=<sid> recorded=<0|1>"
    amx_ktp_audit_test_join <steamid>
        the join decision `ac_check_join` makes for that id
        -> "KTP_AUDIT_TEST: join sid=<sid> source=<none|admin|central>"
    amx_ktp_audit_test_unban <steamid>
        the `.unban` path
        -> "KTP_AUDIT_TEST: unban sid=<sid> cleared=<0|1>"

KTPAdminAudit does not have them yet; they are the plugin half this case is owed.

Gates, in order, each a SKIP that names what it found:
    - KTPAdminAudit is loaded on the runner (it is a fleet-mirrored production
      build, listed in plugins.ini by hand);
    - its version is 2.10.0 or later (plugin-side enforcement);
    - it answers `amx_ktp_audit_test_join` (a KTP_TEST_MODE build with the hooks).
"""
from __future__ import annotations

import contextlib
import re
import time

import pytest

from . import _stage_manifest
from ._timing import scaled

DISPLAY_NAME = "KTP Admin Audit"
FLOOR = "2.10.0"
MAP = "dod_anzio"

# Valid-shaped ids no real account is likely to hold.
BANNED_ID = "STEAM_0:1:999999901"
CONTROL_ID = "STEAM_0:1:999999902"

_REPLY = re.compile(r"KTP_AUDIT_TEST: (?P<kind>\w+) sid=(?P<sid>\S+) (?P<key>\w+)=(?P<value>\w+)")


# SteamIDs are quoted: the engine tokenizer splits a bare one at each colon.
def _hook(hlds, cmd: str, kind: str) -> dict | None:
    m = _REPLY.search(hlds.rcon(cmd))
    return m.groupdict() if m and m.group("kind") == kind else None


def _join(hlds, sid: str) -> str:
    reply = _hook(hlds, f'amx_ktp_audit_test_join "{sid}"', "join")
    assert reply and reply["sid"] == sid, f"no join verdict for {sid}"
    return reply["value"]


def _wait_join_hook(hlds, timeout: float) -> None:
    """After a map change: the plugin answers again once its plugin_init has run."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if _hook(hlds, f'amx_ktp_audit_test_join "{CONTROL_ID}"', "join"):
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"KTPAdminAudit did not answer within {timeout:.0f}s of the map change")


@contextlib.contextmanager
def admin_audit_session(hlds):
    m = re.search(rf"{DISPLAY_NAME}\s+(\S+)", hlds.rcon("amx_ktp_versions"))
    if not m:
        pytest.skip(f"{DISPLAY_NAME} is not loaded on the runner (not in plugins.ini).")
    version = m.group(1)
    if _stage_manifest.as_tuple(version) < _stage_manifest.as_tuple(FLOOR):
        pytest.skip(f"{DISPLAY_NAME} {version} predates plugin-side ban enforcement ({FLOOR}); "
                    f"an in-game ban there is only a kick.")
    if not _hook(hlds, f'amx_ktp_audit_test_join "{CONTROL_ID}"', "join"):
        pytest.skip(f"{DISPLAY_NAME} {version} has no amx_ktp_audit_test_* hooks. OWED: a "
                    f"KTP_TEST_MODE KTPAdminAudit build with them (see this file's docstring), "
                    f"staged on the runner; Tier 2 has no client with a SteamID.")
    # A failed earlier run can leave the test ban in the record file, which outlives restarts.
    hlds.rcon(f'amx_ktp_audit_test_unban "{BANNED_ID}"')
    try:
        yield version
    finally:
        hlds.rcon(f'amx_ktp_audit_test_unban "{BANNED_ID}"')


@pytest.fixture()
def admin_audit(hlds):
    with admin_audit_session(hlds) as version:
        yield version


def test_in_game_ban_is_refused_on_reconnect(hlds, admin_audit):
    assert _join(hlds, BANNED_ID) == "none", "precondition: the test id is already banned"

    ban = _hook(hlds, f'amx_ktp_audit_test_ban "{BANNED_ID}" 0', "ban")
    assert ban and ban["value"] == "1", f"the ban was not recorded: {ban!r}"

    assert _join(hlds, BANNED_ID) == "admin", "a banned id is let back in"
    assert _join(hlds, CONTROL_ID) == "none", "control: an id nobody banned is refused"

    # The table lives in plugin globals; a map change must not empty it.
    hlds.rcon(f"changelevel {MAP}")
    _wait_join_hook(hlds, scaled(60.0))
    assert _join(hlds, BANNED_ID) == "admin", "the ban did not survive a map change"

    unban = _hook(hlds, f'amx_ktp_audit_test_unban "{BANNED_ID}"', "unban")
    assert unban and unban["value"] == "1", f"the unban did not clear the ban: {unban!r}"
    assert _join(hlds, BANNED_ID) == "none", "an unbanned id is still refused"
