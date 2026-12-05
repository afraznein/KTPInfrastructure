"""The fleet check exit-code standard, held per script and per caller.

    0 clean    1 finding    2 could not look (anything that is not a verdict)

Before this file the audit family used four conventions: two scripts exited 2
for drift and 1 for their own failure, one did the reverse, and two folded an
unreachable host into the drift code. A caller that learned one convention read
another script's "could not look" as "found drift", or worse, as a pass.

Each changed script gets its three exit paths here, and each caller gets its
reading of a child's status with the child faked. Nothing touches a host.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
needs_bash = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")

OK, FINDING, COULD_NOT_LOOK = 0, 1, 2

FLEET = {"hosts": [
    {"name": "Alpha", "host": "192.0.2.1", "user": "u", "password": "p", "group": "baremetal"},
    {"name": "Bravo", "host": "192.0.2.2", "user": "u", "password": "p", "group": "baremetal"},
]}


def _load(name, alias, tmp_path, monkeypatch):
    """Import a hyphenated script as a module, against a throwaway fleet config."""
    cfg = tmp_path / "fleet.json"
    cfg.write_text(json.dumps(FLEET), encoding="utf-8")
    monkeypatch.setenv("KTP_AUDIT_FLEET_CONFIG", str(cfg))
    spec = importlib.util.spec_from_file_location(alias, SCRIPTS / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _exec(name, *args, env=None):
    full = dict(os.environ)
    full.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPTS / name), *args],
                          capture_output=True, text=True, env=full, timeout=120)


@pytest.fixture
def codes():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import ktp_exit_codes
        yield ktp_exit_codes
    finally:
        sys.path.remove(str(SCRIPTS))


# ------------------------------------------------------------ the shared module

def test_the_three_codes_are_the_documented_ones(codes):
    assert (codes.OK, codes.FINDING, codes.COULD_NOT_LOOK) == (0, 1, 2)


def test_could_not_look_outranks_a_finding(codes):
    assert codes.verdict(found=False) == OK
    assert codes.verdict(found=True) == FINDING
    assert codes.verdict(found=False, could_not_look=True) == COULD_NOT_LOOK
    assert codes.verdict(found=True, could_not_look=True) == COULD_NOT_LOOK


@pytest.mark.parametrize("status", [2, 3, 4, 5, 64, 78, 126, 127, 137, 139, 255, -9])
def test_an_unknown_child_status_is_never_a_pass(codes, status):
    """THE NEGATIVE CONTROL for every caller that knows only the standard."""
    assert codes.interpret(status) == COULD_NOT_LOOK


def test_only_zero_is_a_pass_and_only_one_is_a_finding(codes):
    assert codes.interpret(0) == OK
    assert codes.interpret(1) == FINDING


def _run_main(codes, main):
    with pytest.raises(SystemExit) as caught:
        codes.run(main)
    return caught.value.code


def test_run_passes_a_verdict_through(codes):
    assert _run_main(codes, lambda: 0) == OK
    assert _run_main(codes, lambda: 1) == FINDING
    assert _run_main(codes, lambda: 2) == COULD_NOT_LOOK


@pytest.mark.parametrize("returned", [None, "drift", True, 1.0])
def test_a_main_that_returns_no_exit_code_is_not_a_pass(codes, returned):
    """A main() that falls off its end returns None. That is not a verdict."""
    assert _run_main(codes, lambda: returned) == COULD_NOT_LOOK


def test_a_crash_is_not_a_finding(codes, capsys):
    """Python exits 1 on an uncaught exception. That is the finding code."""
    def boom():
        raise RuntimeError("the probe died")
    assert _run_main(codes, boom) == COULD_NOT_LOOK
    assert "the probe died" in capsys.readouterr().err


def test_a_sys_exit_message_is_not_a_finding(codes, capsys):
    """sys.exit("ERROR: ...") also exits 1."""
    def refuse():
        sys.exit("ERROR: fleet config not found")
    assert _run_main(codes, refuse) == COULD_NOT_LOOK
    assert "fleet config not found" in capsys.readouterr().err


def test_an_explicit_exit_status_survives_run(codes):
    def explicit(code):
        def main():
            sys.exit(code)
        return main
    assert _run_main(codes, explicit(0)) == OK
    assert _run_main(codes, explicit(1)) == FINDING
    assert _run_main(codes, explicit(3)) == 3


# --------------------------------------------- every changed script: no config
#
# The cheapest could-not-look there is. Before the standard, three of these
# exited 1 here -- the code two of them also used for "drift found".

@pytest.mark.parametrize("script", [
    "audit-fleet-drift.py",
    "ktp-timezone-drift.py",
    "ktp-restart-drift.py",
])
def test_a_missing_fleet_config_is_could_not_look(script, tmp_path):
    pytest.importorskip("paramiko")
    r = _exec(script, env={"KTP_AUDIT_FLEET_CONFIG": str(tmp_path / "absent.json")})
    assert r.returncode == COULD_NOT_LOOK, r.stdout + r.stderr
    assert "fleet config not found" in r.stderr


def test_a_missing_distributor_config_is_could_not_look(tmp_path):
    pytest.importorskip("paramiko")
    r = _exec("audit-distribute-drift.py", "--distributor-dir", str(tmp_path / "absent"))
    assert r.returncode == COULD_NOT_LOOK, r.stdout + r.stderr
    assert "ERROR" in r.stderr


def test_a_config_key_check_with_no_distributor_is_could_not_look(tmp_path):
    r = _exec("audit-config-key-drift.py", "--distributor-dir", str(tmp_path / "absent"))
    assert r.returncode == COULD_NOT_LOOK, r.stdout + r.stderr


@pytest.mark.parametrize("script", [
    "audit-fleet-drift.py",
    "ktp-timezone-drift.py",
    "ktp-restart-drift.py",
    "audit-distribute-drift.py",
    "audit-config-key-drift.py",
])
def test_bad_usage_is_could_not_look(script, tmp_path):
    pytest.importorskip("paramiko")
    cfg = tmp_path / "fleet.json"
    cfg.write_text(json.dumps(FLEET), encoding="utf-8")
    r = _exec(script, "--no-such-flag", env={"KTP_AUDIT_FLEET_CONFIG": str(cfg)})
    assert r.returncode == COULD_NOT_LOOK, r.stdout + r.stderr


# ------------------------------------------------------- audit-fleet-drift.py

@pytest.fixture
def audit(tmp_path, monkeypatch):
    pytest.importorskip("paramiko")
    return _load("audit-fleet-drift.py", "_ktp_exit_audit", tmp_path, monkeypatch)


def test_audit_exit_paths(audit):
    assert audit.audit_exit_code(0, 0, {}) == OK
    assert audit.audit_exit_code(1, 0, {}) == FINDING
    assert audit.audit_exit_code(0, 3, {}) == FINDING
    assert audit.audit_exit_code(0, 0, {"Bravo": "SSH failed"}) == COULD_NOT_LOOK
    assert audit.audit_exit_code(2, 3, {"Bravo": "SSH failed"}) == COULD_NOT_LOOK
    assert audit.audit_exit_code(0, 0, {}, ["Bravo: no instances found"]) == COULD_NOT_LOOK
    assert audit.audit_exit_code(0, 2, {}, ["Bravo: no instances found"]) == COULD_NOT_LOOK


def _audit_main(audit, monkeypatch, tmp_path, snapshots, drift, hltv_unchecked=()):
    """Run main() with the fleet faked: `snapshots` maps host -> error or None."""
    def fake_snapshot(host):
        err = snapshots[host["name"]]
        return (host["name"], "" if err else "=== S ===\nk=v\n", err)

    def fake_report(host_snapshots, errors, include_ignored=False, hltv=None):
        return "report", [], [], {"sysctl": list(drift)}

    monkeypatch.setattr(audit, "run_snapshot", fake_snapshot)
    monkeypatch.setattr(audit, "render_report", fake_report)
    monkeypatch.setattr(audit, "compute_hltv_pairing",
                        lambda hosts, snaps, **kw: ([], list(hltv_unchecked)))
    state = tmp_path / "state.json"
    monkeypatch.setattr(sys, "argv", ["audit", "--out", str(tmp_path / "r.md"),
                                      "--state", str(state)])
    with pytest.raises(SystemExit) as caught:
        audit.main()
    return caught.value.code, state


def test_audit_main_clean_drift_and_partial(audit, monkeypatch, tmp_path, capsys):
    both = {"Alpha": None, "Bravo": None}
    code, _ = _audit_main(audit, monkeypatch, tmp_path, both, [])
    assert code == OK
    assert "hosts reached: 2/2" in capsys.readouterr().err

    code, _ = _audit_main(audit, monkeypatch, tmp_path, both,
                          [("Alpha", "vm.swappiness", "10", "60")])
    assert code == FINDING

    code, _ = _audit_main(audit, monkeypatch, tmp_path,
                          {"Alpha": None, "Bravo": "SSH/snapshot failed"}, [])
    err = capsys.readouterr().err
    assert code == COULD_NOT_LOOK, "a sweep that missed a host exited as clean"
    assert "hosts reached: 1/2" in err
    assert "AUDIT INCOMPLETE" in err


def test_audit_main_with_an_unchecked_hltv_pairing_is_could_not_look(audit, monkeypatch,
                                                                    tmp_path, capsys):
    both = {"Alpha": None, "Bravo": None}
    code, _ = _audit_main(audit, monkeypatch, tmp_path, both, [],
                          hltv_unchecked=["Bravo: no instances found"])
    assert code == COULD_NOT_LOOK
    assert "HLTV pairing not checked: Bravo" in capsys.readouterr().err


def test_audit_main_with_no_snapshot_at_all_is_could_not_look(audit, monkeypatch, tmp_path):
    code, _ = _audit_main(audit, monkeypatch, tmp_path,
                          {"Alpha": "down", "Bravo": "down"}, [])
    assert code == COULD_NOT_LOOK


def test_an_unreached_hosts_drift_is_carried_forward_not_resolved(audit, monkeypatch, tmp_path):
    """Could not look must not read as fixed: the host's items stay in the state."""
    bravo_item = ("Bravo", "vm.swappiness", "10", "60")
    alpha_item = ("Alpha", "kernel.watchdog", "0", "1")
    both = {"Alpha": None, "Bravo": None}
    _, state = _audit_main(audit, monkeypatch, tmp_path, both, [alpha_item, bravo_item])
    assert len(json.loads(state.read_text())["repo_drift"]) == 2

    code, state = _audit_main(audit, monkeypatch, tmp_path,
                              {"Alpha": None, "Bravo": "SSH/snapshot failed"}, [])
    kept = json.loads(state.read_text())["repo_drift"]
    assert code == COULD_NOT_LOOK
    assert kept == [audit.drift_item_key(bravo_item, "sysctl")], (
        "Alpha was reached and is clean, so its item resolves; Bravo was not, so its stays")


# ------------------------------------------------------- ktp-timezone-drift.py

def test_timezone_exit_paths(tmp_path, monkeypatch):
    pytest.importorskip("paramiko")
    tzd = _load("ktp-timezone-drift.py", "_ktp_exit_tz", tmp_path, monkeypatch)
    drift = tzd.Finding("DRIFT", "H", "", "x")
    error = tzd.Finding("ERROR", "H", "", "y")
    info = tzd.Finding("INFO", "H", "", "z")
    assert tzd.exit_code([]) == OK
    assert tzd.exit_code([info]) == OK
    assert tzd.exit_code([drift]) == FINDING
    assert tzd.exit_code([error]) == COULD_NOT_LOOK
    assert tzd.exit_code([drift, error]) == COULD_NOT_LOOK


# ------------------------------------------------------- ktp-restart-drift.py

@pytest.fixture
def restart(tmp_path, monkeypatch):
    pytest.importorskip("paramiko")
    return _load("ktp-restart-drift.py", "_ktp_exit_restart", tmp_path, monkeypatch)


class _Client:
    def close(self):
        pass


def _restart_main(restart, monkeypatch, problems, unreachable=()):
    def connect(entry):
        if entry["name"] in unreachable:
            raise TimeoutError("timed out")
        return _Client()

    monkeypatch.setattr(restart, "connect", connect)
    monkeypatch.setattr(restart, "check_host",
                        lambda name, client, verbose: problems.get(name, []))
    monkeypatch.setattr(sys, "argv", ["restart-drift"])
    return restart.main()


def test_restart_drift_exit_paths(restart, monkeypatch, capsys):
    assert _restart_main(restart, monkeypatch, {}) == OK
    assert "hosts reached: 2/2" in capsys.readouterr().out

    assert _restart_main(restart, monkeypatch, {"Alpha": ["status.sh is ABSENT"]}) == FINDING

    assert _restart_main(restart, monkeypatch, {}, unreachable={"Bravo"}) == COULD_NOT_LOOK
    assert "hosts reached: 1/2" in capsys.readouterr().out


def test_restart_drift_unreachable_outranks_drift(restart, monkeypatch, capsys):
    code = _restart_main(restart, monkeypatch, {"Alpha": ["status.sh is ABSENT"]},
                         unreachable={"Bravo"})
    out = capsys.readouterr().out
    assert code == COULD_NOT_LOOK
    assert "DRIFT: status.sh is ABSENT" in out, "the reached host's drift must still print"


# ---------------------------------------------------- audit-distribute-drift.py

@pytest.fixture
def distribute(tmp_path, monkeypatch):
    pytest.importorskip("paramiko")
    mod = _load("audit-distribute-drift.py", "_ktp_exit_distribute", tmp_path, monkeypatch)
    monkeypatch.setenv("KTP_EXPECTED_INSTANCES", "2")
    dist = tmp_path / "distributor"
    watch = tmp_path / "watch"
    dist.mkdir()
    watch.mkdir()
    (watch / "a.cfg").write_text("x\n", encoding="utf-8", newline="\n")
    (dist / "appsettings.json").write_text(json.dumps(
        {"AppSettings": {"WatchDirectory": str(watch), "WatchPatterns": ["*.cfg"]}}),
        encoding="utf-8")
    (dist / "servers.json").write_text(json.dumps([
        {"name": "A1", "host": "192.0.2.1", "remoteBasePath": "/base-a1", "enabled": True},
        {"name": "B1", "host": "192.0.2.2", "remoteBasePath": "/base-b1", "enabled": True},
    ]), encoding="utf-8")
    mod._dist_dir = dist
    mod._watch = watch
    return mod


def _distribute_main(mod, monkeypatch, listings):
    """`listings` maps target name -> {rel: md5}, "match", or None for unreachable."""
    source = mod.source_inventory(mod._watch, ["*.cfg"])
    good = {rel: digest for rel, (digest, _mtime) in source.items()}
    bases = {"/base-a1": "A1", "/base-b1": "B1"}
    hosts = {"192.0.2.1": "A1", "192.0.2.2": "B1"}

    def connect(host_cfg, timeout=45):
        if listings[hosts[host_cfg["host"]]] is None:
            raise TimeoutError("timed out")
        return _Client()

    def listing_for(command):
        name = next(n for base, n in bases.items() if base in command)
        return good if listings[name] == "match" else listings[name]

    monkeypatch.setattr(mod, "ssh_connect", connect)
    monkeypatch.setattr(mod, "run_remote", lambda client, command, timeout=900: command)
    monkeypatch.setattr(mod, "parse_md5_output", listing_for)
    monkeypatch.setattr(sys, "argv", ["distribute-drift", "--distributor-dir",
                                      str(mod._dist_dir)])
    return mod.main()


def test_distribute_drift_exit_paths(distribute, monkeypatch):
    assert _distribute_main(distribute, monkeypatch,
                            {"A1": "match", "B1": "match"}) == OK
    assert _distribute_main(distribute, monkeypatch,
                            {"A1": "match", "B1": {"a.cfg": "0" * 32}}) == FINDING
    assert _distribute_main(distribute, monkeypatch,
                            {"A1": "match", "B1": None}) == COULD_NOT_LOOK
    assert _distribute_main(distribute, monkeypatch,
                            {"A1": {"a.cfg": "0" * 32}, "B1": None}) == COULD_NOT_LOOK


def test_distribute_drift_short_of_the_expected_fleet_is_could_not_look(
        distribute, monkeypatch, capsys):
    """Both targets match, but the fleet has three: an instance is out of scope."""
    monkeypatch.setenv("KTP_EXPECTED_INSTANCES", "3")
    code = _distribute_main(distribute, monkeypatch, {"A1": "match", "B1": "match"})
    err = capsys.readouterr().err
    assert code == COULD_NOT_LOOK
    assert "targets reached: 2/3" in err
    assert "expected 3" in err


def test_audit_keeps_a_host_whose_snapshot_also_wrote_stderr(audit, monkeypatch, tmp_path,
                                                             capsys):
    """A warning beside a full snapshot is a reached host, not a failed one."""
    def fake_snapshot(host):
        return (host["name"], "=== S ===\nk=v\n",
                "warning: something" if host["name"] == "Bravo" else None)

    def fake_report(host_snapshots, errors, include_ignored=False, hltv=None):
        assert set(host_snapshots) == {"Alpha", "Bravo"} and not errors
        return "report", [], [], {"sysctl": []}

    monkeypatch.setattr(audit, "run_snapshot", fake_snapshot)
    monkeypatch.setattr(audit, "render_report", fake_report)
    monkeypatch.setattr(audit, "compute_hltv_pairing", lambda hosts, snaps, **kw: ([], []))
    monkeypatch.setattr(sys, "argv", ["audit", "--out", str(tmp_path / "r.md")])
    with pytest.raises(SystemExit) as caught:
        audit.main()
    err = capsys.readouterr().err
    assert caught.value.code == OK
    assert "hosts reached: 2/2" in err
    assert "Bravo: stderr (snapshot kept)" in err


# ------------------------------------------------------ ktp-verify-post-swap.sh

def _post_swap(home: Path):
    env = dict(os.environ, HOME=home.as_posix(), KTP_WARMUP_DIR=(home / "none").as_posix())
    return subprocess.run([BASH, (SCRIPTS / "ktp-verify-post-swap.sh").as_posix()],
                          capture_output=True, text=True, env=env, timeout=60)


def _instance(home: Path, port: str) -> Path:
    plugins = home / ("dod-" + port) / "serverfiles" / "dod" / "addons" / "ktpamx" / "plugins"
    plugins.mkdir(parents=True)
    return plugins


@needs_bash
def test_post_swap_clean_is_zero(tmp_path):
    _instance(tmp_path, "27015")
    r = _post_swap(tmp_path)
    assert r.returncode == OK, r.stderr
    assert "instances checked: 1" in r.stdout


@needs_bash
def test_post_swap_leftover_is_a_finding(tmp_path):
    (_instance(tmp_path, "27015") / "x.amxx.new").write_text("")
    r = _post_swap(tmp_path)
    assert r.returncode == FINDING
    assert "UNSWAPPED" in r.stdout


@needs_bash
def test_post_swap_with_no_instance_is_not_a_fully_activated_wave(tmp_path):
    """Run as root, the glob is empty. That used to print OK and exit 0."""
    r = _post_swap(tmp_path)
    assert r.returncode == COULD_NOT_LOOK
    assert "fully activated" not in r.stdout
    assert "COULD NOT LOOK" in r.stderr


@needs_bash
def test_post_swap_with_only_disabled_instances_could_not_look(tmp_path):
    _instance(tmp_path, "27015")
    (tmp_path / "dod-27015" / ".ktp-disabled").write_text("")
    assert _post_swap(tmp_path).returncode == COULD_NOT_LOOK


# ------------------------------------------- caller: ktp-fleet-audit.sh (wrapper)

def _wrapper(tmp_path: Path, child_rc: int, child_output: str):
    """Run the wrapper against a fake checkout whose `python3` is a stub."""
    infra = tmp_path / "infra"
    (infra / "scripts").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(infra)], check=True, capture_output=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "python3"
    stub.write_text("#!/bin/sh\ncat <<'OUT'\n%s\nOUT\nexit %d\n" % (child_output, child_rc),
                    encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = bindir.as_posix() + ":" + subprocess.run(
        [BASH, "-c", "printf %s \"$PATH\""], capture_output=True, text=True).stdout
    env.update(KTP_AUDIT_INFRA_ROOT=infra.as_posix(),
               KTP_AUDIT_STATE_FILE=(tmp_path / "state.json").as_posix(),
               KTP_AUDIT_REPORT_DIR=tmp_path.as_posix())
    return subprocess.run([BASH, (SCRIPTS / "ktp-fleet-audit.sh").as_posix()],
                          capture_output=True, text=True, env=env, timeout=120)


needs_wrapper = pytest.mark.skipif(
    shutil.which(BASH) is None or shutil.which("git") is None or os.name == "nt",
    reason="needs bash, git and an executable stub on PATH",
)


@needs_wrapper
def test_wrapper_clean(tmp_path):
    r = _wrapper(tmp_path, 0, "hosts reached: 5/5")
    assert r.returncode == OK, r.stderr
    assert "Audit clean." in r.stdout


@needs_wrapper
def test_wrapper_drift(tmp_path):
    r = _wrapper(tmp_path, 1, "hosts reached: 5/5")
    assert r.returncode == FINDING, r.stderr
    assert "Audit found drift." in r.stdout


@needs_wrapper
@pytest.mark.parametrize("child_rc", [2, 3, 127])
def test_wrapper_never_reads_could_not_look_as_a_result(tmp_path, child_rc):
    """THE NEGATIVE CONTROL. Exit 2 was this wrapper's 'found drift' until the
    standard; it must now be neither drift nor clean."""
    r = _wrapper(tmp_path, child_rc, "hosts reached: 4/5")
    assert r.returncode == child_rc
    assert "Audit clean." not in r.stdout
    assert "Audit found drift." not in r.stdout
    assert "could not look" in r.stderr


@needs_wrapper
@pytest.mark.parametrize("child_rc", [0, 1])
@pytest.mark.parametrize("output", ["Snapshotting 5 hosts in parallel...", "hosts reached: 4/5"])
def test_wrapper_refuses_a_verdict_its_output_does_not_back(tmp_path, child_rc, output):
    """Belt and braces, and the mixed-deploy guard: an audit predating the
    standard prints no completion line, so its exit status is not believed."""
    r = _wrapper(tmp_path, child_rc, output)
    assert r.returncode == COULD_NOT_LOOK
    assert "Exit code and output disagree" in r.stderr
    assert "Audit clean." not in r.stdout
    assert "Audit found drift." not in r.stdout


@needs_wrapper
def test_wrapper_refuses_a_plain_directory(tmp_path):
    env = dict(os.environ, KTP_AUDIT_INFRA_ROOT=(tmp_path / "not-a-repo").as_posix())
    (tmp_path / "not-a-repo").mkdir()
    r = subprocess.run([BASH, (SCRIPTS / "ktp-fleet-audit.sh").as_posix()],
                       capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 3
    assert r.returncode not in (OK, FINDING)


# --------------------------------------- audit-config-key-drift.py: 2 versus 3

@pytest.fixture
def keydrift(tmp_path, monkeypatch):
    return _load("audit-config-key-drift.py", "_ktp_exit_keydrift", tmp_path, monkeypatch)


def test_config_key_exit_3_is_only_for_ruled_excluded_paths(keydrift):
    targets = [{"name": "A1", "excludePatterns": ["listip.cfg"]},
               {"name": "B1", "excludePatterns": ["listip.cfg"]}]
    ruled = {"listip.cfg": keydrift.reason_excluded_everywhere()}
    assert keydrift.inconclusive_exit_code(ruled, targets) == 3

    unparsable = dict(ruled, **{"configs/x.cfg": "unparsable in the source tree"})
    assert keydrift.inconclusive_exit_code(unparsable, targets) == COULD_NOT_LOOK

    one_target_accepts = [targets[0], {"name": "B1", "excludePatterns": []}]
    assert keydrift.inconclusive_exit_code(ruled, one_target_accepts) == COULD_NOT_LOOK
    assert keydrift.inconclusive_exit_code(ruled, []) == COULD_NOT_LOOK


def test_config_key_exit_3_is_not_a_verdict_to_a_generic_caller(keydrift, codes):
    assert codes.interpret(keydrift.EXIT_RULED_EXCLUDED_ONLY) == COULD_NOT_LOOK
