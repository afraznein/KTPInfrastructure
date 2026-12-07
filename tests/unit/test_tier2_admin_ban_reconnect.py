"""The Tier 2 admin-ban reconnect case, run offline against an emulated server.

The real case needs the tier-2 runner and a KTPAdminAudit test-mode build that
does not exist yet. This drives the same test function through a stand-in, so
the case is shown to pass on plugin-side enforcement, to fail when the join
check ignores the admin table (an in-game ban that is only a kick, as before
2.10.0) or when a map change empties it, and to skip at each gate.
"""

from __future__ import annotations

import shlex

import pytest

from tests.integration import test_admin_ban_reconnect as case


class FakeAdminAudit:
    def __init__(self, *, version="2.10.0", hooks=True, enforces=True, survives_map=True):
        self.version, self.hooks = version, hooks
        self.enforces, self.survives_map = enforces, survives_map
        self.bans: set[str] = set()

    def rcon(self, cmd: str) -> str:
        name, _, rest = cmd.partition(" ")
        args = shlex.split(rest)  # the engine strips quotes, as here
        if name == "amx_ktp_versions":
            return f"KTP Admin Audit    {self.version}\n"
        if name == "changelevel":
            if not self.survives_map:
                self.bans.clear()
            return ""
        if not name.startswith("amx_ktp_audit_test_") or not self.hooks:
            return f"Unknown command: {name}\n"
        sid = args[0]
        if name.endswith("_ban"):
            self.bans.add(sid)
            return f"KTP_AUDIT_TEST: ban sid={sid} recorded=1\n"
        if name.endswith("_unban"):
            cleared = sid in self.bans
            self.bans.discard(sid)
            return f"KTP_AUDIT_TEST: unban sid={sid} cleared={int(cleared)}\n"
        source = "admin" if self.enforces and sid in self.bans else "none"
        return f"KTP_AUDIT_TEST: join sid={sid} source={source}\n"


def _run(server):
    with case.admin_audit_session(server) as version:
        case.test_in_game_ban_is_refused_on_reconnect(server, version)


def test_passes_on_plugin_side_enforcement():
    server = FakeAdminAudit()
    _run(server)
    assert not server.bans, "the session left the test ban behind"


def test_fails_when_the_join_check_ignores_admin_bans():
    with pytest.raises(AssertionError, match="let back in"):
        _run(FakeAdminAudit(enforces=False))


def test_fails_when_a_map_change_empties_the_table():
    with pytest.raises(AssertionError, match="did not survive a map change"):
        _run(FakeAdminAudit(survives_map=False))


@pytest.mark.parametrize("server, why", [
    (FakeAdminAudit(version="2.9.4"), "predates plugin-side ban enforcement"),
    (FakeAdminAudit(hooks=False), "OWED"),
])
def test_skips_at_each_gate(server, why):
    with pytest.raises(pytest.skip.Exception, match=why):
        _run(server)


def test_skips_when_the_plugin_is_not_loaded():
    class NotLoaded(FakeAdminAudit):
        def rcon(self, cmd):
            return "" if cmd == "amx_ktp_versions" else super().rcon(cmd)

    with pytest.raises(pytest.skip.Exception, match="not loaded"):
        _run(NotLoaded())
