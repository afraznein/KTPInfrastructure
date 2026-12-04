"""Small exit-code and re-run defects in the fleet scripts.

Each case pins one behaviour the fleet exit-code standard (scripts/README.md,
"Exit codes") or a re-run of the provisioner depends on: a crash is "could not
look" (2), never "found drift" (1); only root may borrow SUDO_USER as a name; a
hung child cannot hold stage.lock forever; a missing ktp_hosts is 2; the fstab
edit converges on a second run.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def sweep():
    return _load("ktp_wave_sweep_small_defects", "ktp-wave-sweep.py")


@pytest.fixture(scope="module")
def deploy():
    return _load("ktp_deploy_small_defects", "ktp-deploy.py")


# --- ktp-wave-sweep.py -------------------------------------------------------

def test_a_wrapper_crash_is_could_not_look_not_drift(sweep, monkeypatch, capsys):
    def boom():
        raise RuntimeError("unexpected")
    monkeypatch.setattr(sweep, "main", boom)
    assert sweep.run() == 2
    assert "could not look" in capsys.readouterr().err


@pytest.mark.parametrize("rc", [0, 1, 2])
def test_a_verdict_passes_through_unchanged(sweep, monkeypatch, rc):
    monkeypatch.setattr(sweep, "main", lambda: rc)
    assert sweep.run() == rc


# --- ktp-deploy.py: who is recorded ------------------------------------------

def test_a_non_root_user_cannot_record_a_wave_under_another_name(deploy, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setenv("SUDO_USER", "someone-else")
    monkeypatch.delenv("KTP_DEPLOY_ACTOR", raising=False)
    assert deploy.actor() != "someone-else"


def test_root_under_sudo_still_records_the_person(deploy, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setenv("SUDO_USER", "the-operator")
    monkeypatch.delenv("KTP_DEPLOY_ACTOR", raising=False)
    assert deploy.actor() == "the-operator"


# --- ktp-deploy.py: a hung child --------------------------------------------

def test_a_hung_child_is_stopped_and_reported_as_could_not_look(deploy, monkeypatch, capsys):
    monkeypatch.setenv("KTP_DEPLOY_TIMEOUT", "1")
    started = time.monotonic()
    rc = deploy.run_child([sys.executable, "-c", "import time; time.sleep(120)"],
                          str(ROOT), dict(os.environ))
    assert rc == 2
    assert time.monotonic() - started < 60
    assert "sweep" in capsys.readouterr().err


def test_a_child_inside_the_limit_keeps_its_own_exit_code(deploy, monkeypatch):
    monkeypatch.setenv("KTP_DEPLOY_TIMEOUT", "60")
    assert deploy.run_child([sys.executable, "-c", "raise SystemExit(3)"],
                            str(ROOT), dict(os.environ)) == 3


@pytest.mark.parametrize("raw", ["soon", "0", "-5"])
def test_a_bad_timeout_refuses_before_running_anything(deploy, monkeypatch, raw):
    monkeypatch.setenv("KTP_DEPLOY_TIMEOUT", raw)
    with pytest.raises(deploy.CouldNotLook):
        deploy.child_timeout()


# --- ktp-check-plugin-natives.py --------------------------------------------

def test_missing_ktp_hosts_is_exit_2(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "KTP_HOSTS_DIR")}
    r = subprocess.run([sys.executable, str(SCRIPTS / "ktp-check-plugin-natives.py"),
                        "--staged", "KTPMatchHandler.amxx", "--hosts-dir", str(tmp_path)],
                       capture_output=True, text=True, cwd=str(tmp_path), env=env, timeout=60)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "ktp_hosts" in r.stdout


def test_no_workstation_path_is_a_default():
    src = (SCRIPTS / "ktp-check-plugin-natives.py").read_text(encoding="utf-8")
    assert "Nein_" not in src


# --- connect timeouts and temp paths -----------------------------------------

def test_the_install_connect_is_bounded(monkeypatch):
    import types
    seen = {}

    class FakeSSH:
        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, host, **kw):
            seen.update(kw)

    try:
        import paramiko  # noqa: F401
    except ImportError:
        # Scoped to this test, so no later module sees a paramiko with no SSHClient.
        monkeypatch.setitem(sys.modules, "paramiko", types.ModuleType("paramiko"))
    spec = importlib.util.spec_from_file_location(
        "_igfm_connect", SCRIPTS / "install-game-files-manifest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "paramiko", types.SimpleNamespace(SSHClient=FakeSSH))
    monkeypatch.setattr(mod, "pinned_host_key_policy", lambda: None)
    mod.connect("h", "u", "k")
    for key in ("timeout", "banner_timeout", "auth_timeout"):
        assert 0 < seen[key] <= 60, seen


def test_the_build_connect_is_bounded():
    """Inline in main(), so read as a parsed call rather than run."""
    import ast
    tree = ast.parse((SCRIPTS / "build-game-files-manifest.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "attr", "") == "connect"
             and getattr(getattr(n.func, "value", None), "id", "") == "ssh"]
    assert calls
    for call in calls:
        kws = {k.arg: ast.literal_eval(k.value) for k in call.keywords
               if k.arg in ("timeout", "banner_timeout", "auth_timeout")}
        assert set(kws) == {"timeout", "banner_timeout", "auth_timeout"}, kws
        assert all(0 < v <= 60 for v in kws.values())


def test_install_freshness_writes_no_fixed_tmp_path():
    src = (SCRIPTS / "ktp-install-freshness.sh").read_text(encoding="utf-8")
    assert "curl" in src
    assert not re.search(r"(?<![\w$])/tmp/", src)


# --- provision-gameserver.sh re-run hazards ----------------------------------

PROVISION = ROOT / "provision" / "provision-gameserver.sh"


def test_fstab_edit_converges_on_a_second_run(tmp_path):
    bash = shutil.which("bash")
    if bash is None or shutil.which("sed") is None:
        pytest.skip("needs bash and sed")
    src = PROVISION.read_text(encoding="utf-8")
    seds = re.findall(r"^\s*(sed -i '/ext\[234\]/.*?' )/etc/fstab$", src, re.M)
    assert len(seds) == 2, seds
    fstab = tmp_path / "fstab"
    fstab.write_bytes(b"UUID=a / ext4 defaults 0 1\n"
                      b"UUID=b /data ext4 errors=remount-ro 0 2\n"
                      b"UUID=c none swap sw 0 0\n")
    script = "\n".join(s + '"$1"' for s in seds) + "\n"
    for _ in range(2):
        subprocess.run([bash, "-c", script, "fstab-edit", fstab.as_posix()], check=True)
    lines = fstab.read_text().splitlines()
    assert lines[0].split()[3] == "defaults,noatime"
    assert lines[1].split()[3] == "noatime,errors=remount-ro"
    assert lines[2].split()[3] == "sw"


def _provision_block(start, end):
    src = PROVISION.read_text(encoding="utf-8")
    i = src.index(start)
    return src[i:src.index(end, i) + len(end)]


def _bash_or_skip():
    bash = shutil.which("bash")
    if bash is None or os.name == "nt":
        pytest.skip("needs a POSIX bash")
    return bash


def _run_block(block, *, env=None, stdin=None, check=True):
    script = "\n".join(["set -e", 'log_info() { echo "$1"; }', 'log_warn() { echo "$1"; }',
                        'log_error() { echo "$1" >&2; }', block])
    return subprocess.run([_bash_or_skip(), "-c", script], capture_output=True, text=True,
                          timeout=30, input=stdin, env=dict(os.environ, **(env or {})),
                          check=check)


def test_limits_block_is_appended_only_once(tmp_path):
    limits = tmp_path / "limits.conf"
    limits.write_text("* soft core 0\n", newline="\n")
    block = _provision_block("if grep -q '^# KTP Game Server - increased limits'", "\nfi\n")
    block = block.replace("/etc/security/limits.conf", limits.as_posix())
    for _ in range(2):
        _run_block(block)
    text = limits.read_text()
    assert text.startswith("* soft core 0\n")
    assert text.count("# KTP Game Server - increased limits") == 1
    assert "dodserver hard nofile 65535" in text


def test_a_foreign_rc_local_is_kept_aside(tmp_path):
    rc = tmp_path / "rc.local"
    foreign = "#!/bin/sh\necho someone else's\n"
    rc.write_text(foreign, newline="\n")
    block = _provision_block("if [ -f /etc/rc.local ] && ! grep -q", "\nRCEOF\n")
    block = block.replace("/etc/rc.local", rc.as_posix())
    _run_block(block)
    backups = sorted(tmp_path.glob("rc.local.bak.provision-*"))
    assert [b.read_text() for b in backups] == [foreign]
    assert "# KTP Game Server Performance" in rc.read_text()
    # Control: a re-run over the KTP file keeps no second copy.
    _run_block(block)
    assert len(list(tmp_path.glob("rc.local.bak.provision-*"))) == 1


def test_the_summary_never_prints_the_password():
    secret = "Pw-" + "x7" * 10
    block = _provision_block('echo "Provisioning Complete!"', 'echo "IMPORTANT: Reboot required')
    out = _run_block(block + ' to activate lowlatency kernel!"',
                     env={"DODSERVER_PASSWORD": secret, "DODSERVER_USER": "dodserver"}).stdout
    assert "User created: dodserver" in out
    assert secret not in out


@pytest.mark.parametrize("non_interactive,prompts", [("true", False), ("false", True)])
def test_the_oversubscription_prompt_honours_yes(non_interactive, prompts):
    block = _provision_block(
        'if [ "$NUM_CPUS" -gt 4 ] && [ "$AVAIL_GAME_CPUS" -lt "$NUM_SERVERS" ]', "\nfi\n")
    r = _run_block(block + "\necho PASSED", stdin="n", check=False,
                   env={"NUM_CPUS": "8", "AVAIL_GAME_CPUS": "3", "NUM_SERVERS": "5",
                        "RESERVED_CPUS": "2", "NON_INTERACTIVE": non_interactive})
    assert ("PASSED" in r.stdout) is not prompts, r.stdout + r.stderr
