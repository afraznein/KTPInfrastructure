"""The stage tools fail loudly instead of reading a typo or a silent remote command as success.

Each case here was a path that printed success, or "clean", on something that
had not happened: a mistyped `--expect` key left an artifact unpinned after one
warning line, an instance tree that could not be listed read as "zero .new", a
failed chmod reported "done", a one-host restart-script deploy was its own
consensus, an empty runner-manifest read became "no manifest", and the guard
skipped siblings it never named. Nothing here opens a socket.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.unit.fake_fleet import FakeFleet

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS = _ROOT / "scripts"
PLUGINS = "serverfiles/dod/addons/ktpamx/plugins"


def _load(mod_name, filename):
    spec = importlib.util.spec_from_file_location(mod_name, str(_SCRIPTS / filename))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


if "paramiko" not in sys.modules:
    _stub = types.ModuleType("paramiko")
    _stub.SSHClient = object
    _stub.AutoAddPolicy = object
    sys.modules["paramiko"] = _stub

sw = _load("stage_wave_fail_loudly", "stage-wave.py")
d2f = sw.d2f


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    f = FakeFleet(tmp_path / "fleet", d2f.SERVERS)
    f.install(monkeypatch, sw, d2f)
    return f


@pytest.fixture
def plugin(tmp_path):
    p = tmp_path / "local" / "KTPMatchHandler.amxx"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"AMXX-new-build" * 64)
    return d2f.build_artifacts([str(p)], override_remote=None)[0]


# -- stray keys ----------------------------------------------------------------

@pytest.mark.parametrize("flag", ["--expect", "--row-version", "--expect-runner"])
def test_a_key_naming_no_artifact_is_fatal(plugin, flag):
    with pytest.raises(SystemExit) as ex:
        sw.refuse_stray(flag, {"KTPMatchhandler.amxx": "x"}, [plugin])
    assert flag in str(ex.value) and "KTPMatchhandler.amxx" in str(ex.value)


def test_control_a_key_naming_the_artifact_passes(plugin):
    sw.refuse_stray("--expect", {"KTPMatchHandler.amxx": "x"}, [plugin])


def test_every_keyed_flag_is_checked_in_main():
    src = (_SCRIPTS / "stage-wave.py").read_text(encoding="utf-8")
    for flag, var in (("--expect", "expect"), ("--row-version", "row_versions"),
                      ("--expect-runner", "expect_runner")):
        assert f'refuse_stray("{flag}", {var}, artifacts)' in src


# -- the attribution gate ------------------------------------------------------------

def test_parse_attribution_needs_every_instance_listed():
    ok = "/h/dod-27015/serverfiles/x.new\n@@LISTED 27015\n@@LISTED 27016\n__KTP_ATTR_DONE__\n"
    assert sw.parse_attribution([27015, 27016], ok) == (["/h/dod-27015/serverfiles/x.new"], None)
    found, err = sw.parse_attribution([27015, 27016], "@@LISTED 27015\n__KTP_ATTR_DONE__\n")
    assert found is None and "dod-27016" in err


def test_parse_attribution_without_the_completion_token_is_not_clean():
    found, err = sw.parse_attribution([27015], "@@LISTED 27015\n")
    assert found is None and "truncated" in err


def test_an_instance_tree_that_cannot_be_listed_is_an_error_not_clean(fleet):
    shutil.rmtree(fleet.instance("dallas", 27018))
    res = sw.preflight_attribution(["dallas"])["dallas"]
    assert res["found"] is None and "dod-27018" in res["err"]


def test_control_a_listed_fleet_is_still_clean(fleet):
    assert sw.preflight_attribution(["dallas"])["dallas"] == {"found": [], "err": None}


# -- the mode match -------------------------------------------------------------------

def test_a_chmod_that_did_not_run_is_an_error(fleet, plugin):
    fleet.write("denver", 27018, f"{PLUGINS}/{plugin.basename}.new", b"new")
    errs = sw.mode_match(["denver"], [plugin], port_filter={27017, 27018})
    assert "27017:KTPMatchHandler.amxx" in errs["denver"]
    assert "27018" not in errs["denver"]


def test_control_mode_match_on_every_staged_file_is_clean(fleet, plugin):
    for p in (27017, 27018):
        fleet.write("denver", p, f"{PLUGINS}/{plugin.basename}.new", b"new")
    assert sw.mode_match(["denver"], [plugin], port_filter={27017, 27018}) == {}


# -- the success banner ------------------------------------------------------------------

def test_the_banner_names_a_skipped_gate_and_unpinned_artifacts():
    text = sw.success_banner(["a.amxx"], True, False, False)
    assert "attribution gate SKIPPED" in text and "a.amxx not pinned" in text
    assert "attribution clean" not in text


def test_the_banner_names_an_incomplete_mode_match():
    assert "mode-match INCOMPLETE" in sw.success_banner([], False, True, False)


def test_control_a_full_run_says_clean():
    assert sw.success_banner([], False, False, False) == \
        "md5-verified against --expect, attribution clean."


# -- the freshness guard's coverage --------------------------------------------------------

def test_stage_wave_checks_every_sibling_it_loaded():
    assert set(sw._LOADED) == {"deploy-to-fleet.py", "ktp-wave-ledger.py",
                               "ktp-check-plugin-natives.py", "amxx_version.py",
                               "ktp_script_freshness.py"}
    src = (_SCRIPTS / "stage-wave.py").read_text(encoding="utf-8")
    assert 'also=[*_LOADED, "ktp_hostkeys.py", "ktp_fleet_topology.py"]' in src


def test_sync_runner_stack_checks_the_drift_module_and_what_it_loads():
    import ast
    import re as _re
    tree = ast.parse((_SCRIPTS / "sync-runner-stack.py").read_text(encoding="utf-8"))
    also = next(set(ast.literal_eval(kw.value)) for node in ast.walk(tree)
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "require_current"
                for kw in node.keywords if kw.arg == "also")
    drift = (_SCRIPTS / "ktp-tier2-stack-drift.py").read_text(encoding="utf-8")
    loaded = set(_re.findall(r'os\.path\.join\(HERE, "([\w.-]+\.py)"\)', drift))
    assert loaded, "the drift script's sibling loads were not found"
    assert {"ktp-tier2-stack-drift.py", "ktp_hostkeys.py"} | loaded <= also


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", "-C", str(cwd), *args],
        capture_output=True, text=True, check=True)


@pytest.fixture
def guard_repo(tmp_path):
    """An upstream holding a writer and the guard beside it, and a clone of it."""
    up = tmp_path / "upstream"
    (up / "scripts").mkdir(parents=True)
    _git(up, "init", "--initial-branch=main", "-q")
    (up / "scripts" / "writer.py").write_text("print('writer')\n", encoding="utf-8")
    shutil.copy(_SCRIPTS / "ktp_script_freshness.py", up / "scripts" / "ktp_script_freshness.py")
    _git(up, "add", "-A")
    _git(up, "commit", "-qm", "writer and guard")
    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", str(up), str(work))
    return work


def _guard_from(path):
    spec = importlib.util.spec_from_file_location("guard_beside_writer", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_stale_guard_beside_its_caller_fails_the_check(guard_repo):
    g = guard_repo / "scripts" / "ktp_script_freshness.py"
    g.write_text(g.read_text(encoding="utf-8") + "\n# older\n", encoding="utf-8")
    problems = _guard_from(g).check(str(guard_repo / "scripts" / "writer.py"))
    assert len(problems) == 1 and "ktp_script_freshness.py DIFFERS" in problems[0]


def test_control_a_current_guard_beside_its_caller_passes(guard_repo):
    g = guard_repo / "scripts" / "ktp_script_freshness.py"
    assert _guard_from(g).check(str(guard_repo / "scripts" / "writer.py")) == []


# -- deploy-restart-script consensus -----------------------------------------------------

drs = _load("deploy_restart_script_fail_loudly", "deploy-restart-script.py")
OLD, NEW, HAND = "a" * 32, "b" * 32, "c" * 32


def test_a_single_host_cannot_be_its_own_consensus():
    fleet = {"atlanta": HAND, "dallas": OLD, "denver": OLD, "newyork": OLD, "chicago": OLD}
    assert drs.consensus_of(fleet, NEW) is None


def test_a_soaked_host_does_not_break_the_consensus():
    fleet = {"atlanta": OLD, "dallas": OLD, "denver": NEW, "newyork": OLD, "chicago": OLD}
    assert drs.consensus_of(fleet, NEW) == OLD


def test_unreachable_and_absent_hosts_are_left_out():
    fleet = {"atlanta": OLD, "dallas": "ERROR", "denver": None, "newyork": OLD, "chicago": OLD}
    assert drs.consensus_of(fleet, NEW) == OLD


def test_phase_one_reads_every_host_not_the_target_subset():
    src = (_SCRIPTS / "deploy-restart-script.py").read_text(encoding="utf-8")
    assert "    for name in SERVERS:\n        try:\n            m, data = fetch_deployed" in src


# -- stage-runner manifest read ---------------------------------------------------------------

sr = _load("stage_runner_fail_loudly", "stage-runner.py")


def test_an_absent_manifest_is_empty():
    assert sr.parse_manifest_read("@@ABSENT") == {}


def test_an_empty_read_of_a_present_manifest_is_fatal():
    with pytest.raises(SystemExit) as ex:
        sr.parse_manifest_read("@@PRESENT")
    assert "read back empty" in str(ex.value)


def test_an_unanswered_probe_is_fatal_not_absent():
    with pytest.raises(SystemExit):
        sr.parse_manifest_read("")


def test_control_a_present_manifest_parses():
    assert sr.parse_manifest_read('@@PRESENT\n{"a.amxx": {"md5": "x"}}') == {"a.amxx": {"md5": "x"}}


def test_the_stage_tools_chown_what_they_write():
    for name in ("stage-runner.py", "sync-runner-stack.py"):
        src = (_SCRIPTS / name).read_text(encoding="utf-8")
        assert "chown --reference=" in src and "@@CHOWNED" in src and "@@MOVED" in src


# -- deploy-to-fleet summary -------------------------------------------------------------------

def test_the_next_hint_prints_after_a_clean_run(plugin, capsys):
    outcomes = [d2f.Outcome("atlanta", 27015, plugin.basename, "ok")]
    d2f.print_summary(outcomes, [plugin], dry_run=False, expected_instances=[("atlanta", 27015)])
    assert "NEXT:" in capsys.readouterr().out


def test_the_next_hint_is_withheld_after_a_failure(plugin, capsys):
    outcomes = [d2f.Outcome("atlanta", 27015, plugin.basename, "sftp_fail", "x")]
    d2f.print_summary(outcomes, [plugin], dry_run=False, expected_instances=[("atlanta", 27015)])
    assert "NEXT:" not in capsys.readouterr().out
