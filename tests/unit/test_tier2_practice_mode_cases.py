"""The Tier 2 KTPPracticeMode cases, run offline against an emulated server.

The real cases need the tier-2 runner and a staged test-mode build. This drives
the same test functions through a stand-in for that server, so the assertions
are shown to pass on the fixed exit (1.4.12), to fail on the exit it replaced
(1.4.11 wrote the cached base name over whatever hostname was there), to skip on
a build without the commands, and to fail when the manifest says one was staged.
"""

from __future__ import annotations

import re

import pytest

from tests.integration import test_practice_mode_enter_exit as cases
from tests.integration import test_practice_mode_grenade_refill as refill

_SET = re.compile(r'^(hostname|mp_timelimit|sv_cheats) (.+)$')


class FakePracticeServer:
    """Just enough of a KTPPracticeMode test build to answer the cases' rcons."""

    def __init__(self, *, hooks=True, old_exit=False, version="1.4.12"):
        self.hooks = hooks
        self.old_exit = old_exit
        self.version = version
        self.base = "KTP Smoke Test"  # what the plugin cached at boot
        # An earlier match-flow test can leave a suffix on the live name.
        self.cvars = {"hostname": self.base + " - KTP - LIVE - 1ST HALF",
                      "mp_timelimit": "999", "sv_cheats": "0"}
        self.practice = False
        self.saved_timelimit = -1.0

    def rcon(self, cmd: str) -> str:
        if cmd in self.cvars:
            return f'"{cmd}" is "{self.cvars[cmd]}"\n'
        m = _SET.match(cmd)
        if m:
            self.cvars[m.group(1)] = m.group(2).strip('"')
            return ""
        if cmd == "amx_ktp_versions":
            return f"KTP Practice Mode    {self.version}\n"
        name, _, arg = cmd.partition(" ")
        if name in ("amx_ktp_prac_test_enter", "amx_ktp_prac_test_exit") and not self.hooks:
            return f"Unknown command: {name}\n"
        if name == "amx_ktp_prac_test_enter":
            if self.practice:
                return "[KTPPracticeMode] TEST enter entered=0\n"
            self.practice = True
            self.cvars["hostname"] = self.base + " - PRACTICE"
            self.saved_timelimit = float(self.cvars["mp_timelimit"])
            self.cvars["mp_timelimit"] = "99"
            self.cvars["sv_cheats"] = "1"
            return "[KTPPracticeMode] TEST enter entered=1\n"
        if name == "amx_ktp_prac_test_exit":
            if not self.practice:
                return "[KTPPracticeMode] TEST exit skipped=not_in_practice\n"
            self.practice = False
            self.cvars["mp_timelimit"] = f"{self.saved_timelimit:f}"
            self.cvars["sv_cheats"] = "0"
            if self.old_exit:
                self.cvars["hostname"] = self.base
            else:
                pos = self.cvars["hostname"].find(" - PRACTICE")
                if pos != -1:
                    self.cvars["hostname"] = self.cvars["hostname"][:pos].rstrip()
            return f"[KTPPracticeMode] TEST exit reason={int(arg or 0)}\n"
        return f"Unknown command: {name}\n"


def _run(case, server):
    with cases.practice_session(server):
        case(server, None)


CASES = [cases.test_enter_and_exit_restore_hostname_timelimit_and_cheats,
         cases.test_exit_leaves_a_match_hostname_alone]


@pytest.mark.parametrize("case", CASES)
def test_cases_pass_on_the_fixed_exit(case):
    server = FakePracticeServer()
    before = dict(server.cvars)
    _run(case, server)
    assert server.cvars == before, "the session did not put the server back"
    assert not server.practice


def test_match_hostname_case_fails_on_the_old_exit():
    server = FakePracticeServer(old_exit=True, version="1.4.11")
    with pytest.raises(AssertionError, match="rewrote a hostname it does not own"):
        _run(cases.test_exit_leaves_a_match_hostname_alone, server)


def test_round_trip_case_passes_on_the_old_exit_too():
    # The round trip was correct before 1.4.12; only the match-name case is a regression net.
    _run(cases.test_enter_and_exit_restore_hostname_timelimit_and_cheats,
         FakePracticeServer(old_exit=True, version="1.4.11"))


@pytest.mark.parametrize("case", CASES)
def test_cases_skip_on_a_build_without_the_commands(case, monkeypatch):
    monkeypatch.setattr(cases, "_STAGED_HAS_HOOKS", False)
    with pytest.raises(pytest.skip.Exception, match="OWED"):
        _run(case, FakePracticeServer(hooks=False, version="1.4.11"))


def test_cases_fail_when_the_manifest_says_the_build_was_staged(monkeypatch):
    monkeypatch.setattr(cases, "_STAGED_HAS_HOOKS", True)
    with pytest.raises(pytest.fail.Exception, match="stage manifest records"):
        _run(cases.test_exit_leaves_a_match_hostname_alone, FakePracticeServer(hooks=False))


def test_a_restore_that_skips_the_timelimit_is_caught():
    class NoTimelimitRestore(FakePracticeServer):
        def rcon(self, cmd):
            keep = self.cvars["mp_timelimit"] if cmd.startswith("amx_ktp_prac_test_exit") else None
            out = super().rcon(cmd)
            if keep is not None and "reason=" in out:
                self.cvars["mp_timelimit"] = keep
            return out

    # Caught at the first case's precondition: the warm-up exit already left 99 behind.
    with pytest.raises(AssertionError, match="99"):
        _run(cases.test_enter_and_exit_restore_hostname_timelimit_and_cheats,
             NoTimelimitRestore())


@pytest.mark.parametrize("reported", ["1.4.12", "1.4.12+test", "1.4.12-test"])
def test_refill_version_pin_accepts_a_test_marker(reported, monkeypatch):
    monkeypatch.setattr(refill, "EXPECTED_KTPPRACTICEMODE_VERSION", "1.4.12")
    refill.test_practice_mode_loaded_and_version_pin(FakePracticeServer(version=reported))


@pytest.mark.parametrize("reported", ["1.4.11", "1.4.11+test", "1.4.13+test", "1.4.120"])
def test_refill_version_pin_rejects_a_wrong_base(reported, monkeypatch):
    monkeypatch.setattr(refill, "EXPECTED_KTPPRACTICEMODE_VERSION", "1.4.12")
    with pytest.raises(AssertionError, match="version drift"):
        refill.test_practice_mode_loaded_and_version_pin(FakePracticeServer(version=reported))
