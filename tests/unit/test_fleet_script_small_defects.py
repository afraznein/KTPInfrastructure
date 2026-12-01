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

@pytest.mark.parametrize("name", ["install-game-files-manifest.py",
                                  "build-game-files-manifest.py"])
def test_every_ssh_connect_is_bounded(name):
    src = (SCRIPTS / name).read_text(encoding="utf-8")
    calls = re.findall(r"ssh\.connect\((.*?)\)", src, re.S)
    assert calls, "no ssh.connect found in %s" % name
    for call in calls:
        assert "timeout=" in call and "banner_timeout=" in call, call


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


def test_limits_block_is_appended_only_once():
    src = PROVISION.read_text(encoding="utf-8")
    guard = src.index("grep -q '^# KTP Game Server - increased limits' /etc/security/limits.conf")
    append = src.index("cat >> /etc/security/limits.conf")
    assert guard < append


def test_a_foreign_rc_local_is_kept_aside():
    src = PROVISION.read_text(encoding="utf-8")
    backup = src.index("cp -p /etc/rc.local")
    overwrite = src.index("cat > /etc/rc.local")
    assert backup < overwrite


def test_the_summary_never_prints_the_password():
    src = PROVISION.read_text(encoding="utf-8")
    assert not re.search(r'^echo .*\$DODSERVER_PASSWORD', src, re.M)


def test_the_oversubscription_prompt_honours_yes():
    src = PROVISION.read_text(encoding="utf-8")
    assert "${YES" not in src
    assert 'if [ "$NON_INTERACTIVE" != true ]; then' in src
