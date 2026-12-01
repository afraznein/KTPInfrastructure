"""The push path, exercised end to end against a fake fleet.

Upload, md5-mismatch handling, the attribution gate, `--pull-live`, the mode
match, the verify-deploy verdict and the restart script's swap loop had no test
at all, and they are the code a wave runs through. Each case here runs the real
function against `fake_fleet.FakeFleet`: paramiko is replaced by local
directories and the remote shell commands run through bash, so a change to a
remote command is exercised rather than read.

Nothing here opens a socket or touches a host.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.source_anchors import HASH, code_text
from tests.unit.fake_fleet import FakeFleet

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SCRIPTS = os.path.join(_ROOT, "scripts")
RESTART = os.path.join(_SCRIPTS, "ktp-scheduled-restart.sh.example")

PLUGINS = "serverfiles/dod/addons/ktpamx/plugins"
MODULES = "serverfiles/dod/addons/ktpamx/modules"


def _load(mod_name, filename):
    spec = importlib.util.spec_from_file_location(mod_name, os.path.join(_SCRIPTS, filename))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


if "paramiko" not in sys.modules:
    _stub = types.ModuleType("paramiko")
    _stub.SSHClient = object
    _stub.AutoAddPolicy = object
    sys.modules["paramiko"] = _stub

sw = _load("stage_wave_fake_ssh", "stage-wave.py")
d2f = sw.d2f


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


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


# -- upload -------------------------------------------------------------------

def test_upload_lands_a_verified_new_beside_the_live_file(fleet, plugin):
    out = d2f.deploy_to_instance("denver", d2f.SERVERS["denver"], 27018, [plugin], dry_run=False)
    assert [o.status for o in out] == ["ok"]
    staged = fleet.instance("denver", 27018) / PLUGINS / "KTPMatchHandler.amxx.new"
    assert md5(staged.read_bytes()) == plugin.md5


def test_an_md5_mismatch_is_a_failure_not_a_pass(fleet, plugin):
    fleet.put_faults[("denver", 27018, plugin.basename)] = "corrupt"
    out = d2f.deploy_to_instance("denver", d2f.SERVERS["denver"], 27018, [plugin], dry_run=False)
    assert [o.status for o in out] == ["md5_mismatch"]
    assert "md5_mismatch" in d2f.FAIL_STATUSES


def test_a_refused_upload_is_an_sftp_failure(fleet, plugin):
    fleet.put_faults[("denver", 27018, plugin.basename)] = "raise"
    out = d2f.deploy_to_instance("denver", d2f.SERVERS["denver"], 27018, [plugin], dry_run=False)
    assert [o.status for o in out] == ["sftp_fail"]


def test_an_unreachable_host_fails_every_artifact(fleet, plugin):
    fleet.down.add("denver")
    out = d2f.deploy_to_instance("denver", d2f.SERVERS["denver"], 27018, [plugin], dry_run=False)
    assert [o.status for o in out] == ["ssh_fail"]


def test_stage_reports_every_instance_and_its_failures(fleet, plugin):
    fleet.put_faults[("atlanta", 27016, plugin.basename)] = "raise"
    outcomes, missing = sw.stage(["atlanta"], [plugin], parallel=1)
    assert missing == []
    by_port = {o.port: o.status for o in outcomes}
    assert by_port == {27015: "ok", 27016: "sftp_fail", 27017: "ok", 27018: "ok", 27019: "ok"}


# -- the attribution gate -------------------------------------------------------

def test_attribution_is_clean_on_an_empty_fleet(fleet):
    res = sw.preflight_attribution(["atlanta", "chicago"])
    assert res == {"atlanta": {"found": [], "err": None}, "chicago": {"found": [], "err": None}}


def test_attribution_finds_a_leftover_new_in_every_swap_glob(fleet):
    fleet.write("dallas", 27017, f"{MODULES}/dodx_ktp_i386.so.new", b"x")
    fleet.write("dallas", 27019, "serverfiles/engine_i486.so.new", b"x")
    found = sw.preflight_attribution(["dallas"])["dallas"]["found"]
    assert len(found) == 2
    assert any(f.endswith("dod-27017/serverfiles/dod/addons/ktpamx/modules/dodx_ktp_i386.so.new")
               for f in found)


def test_attribution_is_scoped_to_the_selected_ports(fleet):
    fleet.write("dallas", 27017, f"{PLUGINS}/x.amxx.new", b"x")
    assert sw.preflight_attribution(["dallas"], port_filter={27018})["dallas"]["found"] == []


def test_attribution_on_an_unreachable_host_is_an_error_not_clean(fleet):
    fleet.down.add("newyork")
    res = sw.preflight_attribution(["newyork"])["newyork"]
    assert res["found"] is None and res["err"]


# -- --pull-live ------------------------------------------------------------------

def test_pull_live_names_each_copy_by_instance_and_md5(fleet, plugin, tmp_path):
    live = b"AMXX-live-build"
    fleet.write("denver", 27018, f"{PLUGINS}/{plugin.basename}", live)
    saved, errs = sw.pull_live(["denver"], [plugin], str(tmp_path / "rb"), port_filter={27018})
    assert errs == []
    (hk, port, base, got, local, _stamp), = saved
    assert (hk, port, base, got) == ("denver", 27018, plugin.basename, md5(live))
    assert os.path.basename(local) == f"{plugin.basename}.denver-27018.{md5(live)}"
    assert Path(local).read_bytes() == live


def test_pull_live_reports_an_absent_live_file_as_an_error(fleet, plugin, tmp_path):
    saved, errs = sw.pull_live(["denver"], [plugin], str(tmp_path / "rb"), port_filter={27018})
    assert saved == []
    assert errs and "ABSENT" in errs[0][3]


def test_pull_live_reports_an_unreachable_host(fleet, plugin, tmp_path):
    fleet.down.add("denver")
    _saved, errs = sw.pull_live(["denver"], [plugin], str(tmp_path / "rb"))
    assert errs and errs[0][0] == "denver" and "connect" in errs[0][3]


# -- the mode match ----------------------------------------------------------------

def test_mode_match_copies_the_live_mode_and_defaults_to_644(fleet, plugin):
    live = fleet.write("denver", 27018, f"{PLUGINS}/{plugin.basename}", b"live")
    fleet.write("denver", 27018, f"{PLUGINS}/{plugin.basename}.new", b"new")
    fleet.write("denver", 27017, f"{PLUGINS}/{plugin.basename}.new", b"new")
    os.chmod(live, 0o755)
    assert sw.mode_match(["denver"], [plugin], port_filter={27017, 27018}) == {}
    cmds = [c for hk, c in fleet.exec_log if hk == "denver"]
    assert any("chmod --reference=" in c and "|| chmod 644" in c for c in cmds)
    if sys.platform != "win32":
        def mode(port):
            p = fleet.instance("denver", port) / PLUGINS / f"{plugin.basename}.new"
            return stat.S_IMODE(p.stat().st_mode)
        assert mode(27018) == 0o755
        assert mode(27017) == 0o644


def test_mode_match_reports_an_unreachable_host(fleet, plugin):
    fleet.down.add("denver")
    assert "denver" in sw.mode_match(["denver"], [plugin])


# -- the verify-deploy verdict -------------------------------------------------------

vd = _load("ktp_verify_deploy_fake_ssh", "ktp-verify-deploy.py")
REF = "74.91.121.9:27015"
GOOD = {"addons/ktpamx/plugins/KTPMatchHandler.amxx": "a" * 64,
        "addons/ktpamx/modules/dodx_ktp_i386.so": "b" * 64}


def _verify(monkeypatch, manifests=None, new_files=None, down=(), runtime=None):
    """verify_fleet with SSH and rcon replaced: every instance returns GOOD unless told."""
    manifests, new_files = manifests or {}, new_files or {}

    def connect(host, *a, **k):
        return None if host in down else types.SimpleNamespace(host=host, close=lambda: None)

    monkeypatch.setattr(vd, "ssh_connect", connect)
    monkeypatch.setattr(vd, "collect_artifacts",
                        lambda ssh, port, *a: dict(manifests.get((ssh.host, port), GOOD)))
    monkeypatch.setattr(vd, "list_new_files",
                        lambda ssh, port: list(new_files.get((ssh.host, port), [])))
    if runtime is not None:
        monkeypatch.setattr(vd, "collect_runtime_versions",
                            lambda host, port, *a, **k: runtime.get((host, port), runtime["ref"]))
    return vd.verify_fleet(REF, "all", include_engine=False, check_runtime=runtime is not None)


def test_verify_is_green_when_every_instance_matches_the_reference(monkeypatch):
    rep = _verify(monkeypatch)
    assert rep["overall"] == "green"
    assert rep["counts"] == {"green": 24}


def test_verify_is_red_on_hash_drift(monkeypatch):
    bad = dict(GOOD, **{"addons/ktpamx/plugins/KTPMatchHandler.amxx": "c" * 64})
    rep = _verify(monkeypatch, manifests={("66.163.114.109", 27018): bad})
    assert rep["overall"] == "red"
    assert rep["instances"]["DEN4"]["drift"][0]["path"].endswith("KTPMatchHandler.amxx")


def test_verify_is_red_on_a_lingering_new(monkeypatch):
    rep = _verify(monkeypatch, new_files={("74.91.123.64", 27016): ["engine_i486.so.new"]})
    assert rep["overall"] == "red" and rep["instances"]["NYC2"]["status"] == "red"


def test_verify_is_red_on_a_missing_file(monkeypatch):
    short = {"addons/ktpamx/plugins/KTPMatchHandler.amxx": "a" * 64}
    rep = _verify(monkeypatch, manifests={("74.91.126.55", 27015): short})
    assert rep["instances"]["DAL1"]["missing"] == ["addons/ktpamx/modules/dodx_ktp_i386.so"]
    assert rep["overall"] == "red"


def test_verify_is_yellow_on_an_extra_file(monkeypatch):
    extra = dict(GOOD, **{"addons/ktpamx/plugins/stray.amxx": "d" * 64})
    rep = _verify(monkeypatch, manifests={("172.238.176.101", 27016): extra})
    assert rep["overall"] == "yellow"


def test_verify_never_reads_an_unreachable_host_as_green(monkeypatch):
    rep = _verify(monkeypatch, down={"172.238.176.101"})
    assert rep["overall"] == "yellow"
    assert rep["counts"]["unreachable"] == 4


def test_verify_is_red_on_runtime_version_drift(monkeypatch):
    ref = {"KTPMatchHandler": {"version": "0.10.180", "sha": "abc"}}
    old = {"KTPMatchHandler": {"version": "0.10.179", "sha": "def"}}
    rep = _verify(monkeypatch, runtime={"ref": ref, ("66.163.114.109", 27015): old})
    assert rep["overall"] == "red"
    assert rep["instances"]["DEN1"]["runtime_drift"][0]["actual_version"] == "0.10.179"


# -- the restart script's swap loop ---------------------------------------------------

SWAP_START = 'log "Checking for staged .new files..."'
SWAP_END = "# Start All Servers"

SWAP_PRELUDE = """\
HOME=$(pwd)
log() { echo "[t] $1"; }
PORTS=(27015 27016)
WARMUP_PRESENT=0
"""
SWAP_EPILOGUE = 'echo "RESULT swapped=$SWAP_COUNT failed=$SWAP_FAILED"\n'


@pytest.fixture(scope="module")
def restart_body():
    with open(RESTART, encoding="utf-8") as fh:
        return code_text(fh.read(), flavour=HASH, origin="ktp-scheduled-restart.sh.example")


def run_swap(restart_body, home: Path, prelude_extra: str = ""):
    script = home / "_swap.sh"
    with open(script, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(SWAP_PRELUDE + prelude_extra)
        fh.write(restart_body.body(SWAP_START, SWAP_END))
        fh.write(SWAP_EPILOGUE)
    r = subprocess.run([os.environ.get("KTP_TEST_BASH", "bash"), "_swap.sh"], cwd=home,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=120)
    assert r.returncode == 0, r.stderr
    res = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")][-1]
    return r.stdout, dict(kv.split("=", 1) for kv in res.split()[1:])


def _tree(home: Path, port: int, rel: str, data: bytes) -> Path:
    p = home / f"dod-{port}" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_swap_moves_every_staged_new_into_place(restart_body, tmp_path):
    for port in (27015, 27016):
        _tree(tmp_path, port, "serverfiles/engine_i486.so", b"old")
        _tree(tmp_path, port, "serverfiles/engine_i486.so.new", b"new")
        _tree(tmp_path, port, f"{PLUGINS}/KTPMatchHandler.amxx.new", b"plugin")
    out, res = run_swap(restart_body, tmp_path)
    assert res == {"swapped": "4", "failed": "0"}
    for port in (27015, 27016):
        assert (tmp_path / f"dod-{port}/serverfiles/engine_i486.so").read_bytes() == b"new"
        assert not list((tmp_path / f"dod-{port}").rglob("*.new"))
    assert "[27015] swapped: engine_i486.so" in out


def test_swap_with_nothing_staged_says_so(restart_body, tmp_path):
    _tree(tmp_path, 27015, "serverfiles/engine_i486.so", b"old")
    out, res = run_swap(restart_body, tmp_path)
    assert res == {"swapped": "0", "failed": "0"}
    assert "nothing to swap" in out


def test_swap_ignores_a_new_outside_the_four_globs(restart_body, tmp_path):
    _tree(tmp_path, 27015, "serverfiles/dod/maps/foo.bsp.new", b"x")
    _out, res = run_swap(restart_body, tmp_path)
    assert res["swapped"] == "0"
    assert (tmp_path / "dod-27015/serverfiles/dod/maps/foo.bsp.new").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_swap_restores_the_executable_bit(restart_body, tmp_path):
    new = _tree(tmp_path, 27015, "serverfiles/hlds_linux.new", b"elf")
    os.chmod(new, 0o644)
    run_swap(restart_body, tmp_path)
    assert os.stat(tmp_path / "dod-27015/serverfiles/hlds_linux").st_mode & stat.S_IXUSR
