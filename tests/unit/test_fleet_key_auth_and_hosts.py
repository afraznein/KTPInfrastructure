"""Fleet scripts take a per-person key and use the shared host-key policy.

`run-fleet-script.py` imports no password once a key is configured, so a child that
reads only the password refuses to start for a key-only user.

paramiko is a recorder throughout; no socket is opened.
"""

from __future__ import annotations

import importlib.util
import sys
import types
import zoneinfo
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
ENV = ("KTP_FLEET_SSH_KEY", "KTP_FLEET_SSH_PASSWORD", "KTP_RCON_PASSWORD", "KTP_HOSTS_DIR",
       "KTP_PROJECT_ROOT", "KTP_HOSTKEY_OVERRIDE")


class Recorder:
    calls: list = []

    def __init__(self):
        self.policy = None

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, host, **kw):
        type(self).calls.append((host, kw, self.policy))

    def close(self):
        pass


@pytest.fixture
def ssh(monkeypatch, tmp_path):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    Recorder.calls = []
    fake = types.ModuleType("paramiko")
    fake.SSHClient, fake.AutoAddPolicy, fake.SSHException = Recorder, object, Exception
    monkeypatch.setitem(sys.modules, "paramiko", fake)
    for name in ("deploy_to_fleet", "ktp_wave_ledger", "ktp_hosts", "ktp_hosts_connect"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return Recorder


def _load(monkeypatch, filename):
    name = "_t_" + filename.replace("-", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    return mod


def _key(tmp_path, monkeypatch):
    key = tmp_path / "id_person"
    key.write_text("not a key", encoding="utf-8")
    monkeypatch.setenv("KTP_FLEET_SSH_KEY", str(key))
    return str(key)


def _only_the_key(kw, key):
    assert kw["key_filename"] == key
    assert kw["allow_agent"] is False and kw["look_for_keys"] is False
    assert "password" not in kw


# -- a key-only user -------------------------------------------------------------------

def test_the_verify_runs_on_a_key_alone(ssh, tmp_path, monkeypatch):
    vd = _load(monkeypatch, "ktp-verify-deploy.py")
    key = _key(tmp_path, monkeypatch)
    assert vd.resolve_credentials(need_rcon=False) == []
    assert vd.ssh_connect("192.0.2.1") is not None
    (_host, kw, _policy), = ssh.calls
    _only_the_key(kw, key)


def test_the_verify_refuses_a_missing_key_file_without_trying_the_password(ssh, monkeypatch, capsys):
    vd = _load(monkeypatch, "ktp-verify-deploy.py")
    monkeypatch.setenv("KTP_FLEET_SSH_KEY", "/no/such/key")
    monkeypatch.setenv("KTP_FLEET_SSH_PASSWORD", "fixture")
    monkeypatch.setattr(vd, "require_current", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["ktp-verify-deploy.py"])
    assert vd.main() == vd.EXIT_NO_CREDENTIAL
    assert "names a file that does not exist" in capsys.readouterr().err
    assert ssh.calls == []


@pytest.mark.parametrize("with_key", [True, False])
def test_the_restart_deploy_uses_the_key_else_the_password(ssh, tmp_path, monkeypatch, with_key):
    drs = _load(monkeypatch, "deploy-restart-script.py")
    monkeypatch.setenv("KTP_FLEET_SSH_PASSWORD", "fixture")
    key = _key(tmp_path, monkeypatch) if with_key else None
    monkeypatch.setattr(ssh, "open_sftp", lambda self: (_ for _ in ()).throw(RuntimeError("stop")),
                        raising=False)
    with pytest.raises(RuntimeError, match="stop"):
        drs.fetch_deployed("192.0.2.1", drs.fleet_auth())
    (_host, kw, _policy), = ssh.calls
    if with_key:
        _only_the_key(kw, key)
    else:
        assert kw["password"] == "fixture" and "key_filename" not in kw


# -- no tz database --------------------------------------------------------------------

@pytest.mark.parametrize("filename,func", [("deploy-restart-script.py", "in_swap_window"),
                                           ("tick-ab-arm.py", "in_window")])
def test_the_restart_window_is_known_without_a_tz_database(ssh, monkeypatch, filename, func):
    def absent(key):
        raise zoneinfo.ZoneInfoNotFoundError(key)
    monkeypatch.setattr(zoneinfo, "ZoneInfo", absent)
    inside = getattr(_load(monkeypatch, filename), func)
    # 03:00 and 12:00 Eastern, in winter and in summer.
    for month, offset in ((12, 5), (7, 4)):
        day = datetime(2026, month, 2, tzinfo=timezone.utc).timestamp()
        assert inside(day + (3 + offset) * 3600)
        assert not inside(day + (12 + offset) * 3600)


# -- the host-key policy ---------------------------------------------------------------

HOSTS = '''
SERVERS = {
    "data": {"host": "192.0.2.10", "user": "root", "key": "~/id_data"},
    "denver": {"host": "192.0.2.20", "user": "dodserver", "password": "fixture"},
    "denver-root": {"host": "192.0.2.20", "user": "root", "password": "fixture"},
    "bare": {"host": "192.0.2.30", "user": "root"},
}
def connect(*a, **k):
    raise AssertionError("connected outside the shared policy")
def run(client, cmd, **k):
    raise RuntimeError("stop after connecting")
'''


@pytest.fixture
def hosts(ssh, tmp_path, monkeypatch):
    d = tmp_path / "project"
    d.mkdir()
    (d / "ktp_hosts.py").write_text(HOSTS, encoding="utf-8")
    monkeypatch.setenv("KTP_HOSTS_DIR", str(d))
    monkeypatch.setattr(sys, "path", list(sys.path))
    return ssh


def _assert_pinned(calls, host):
    (got, kw, policy), = calls
    assert got == host
    assert type(policy).__name__ == "PinnedHostKeyPolicy"
    assert kw["allow_agent"] is False and kw["look_for_keys"] is False

    class Key:
        def get_name(self): return "ssh-ed25519"
        def asbytes(self): return b"some other machine"
    with pytest.raises(Exception, match="KTP_HOSTKEY_UNKNOWN"):
        policy.missing_host_key(None, got, Key())


def test_the_mysql_reader_connects_under_the_pinned_policy(hosts, monkeypatch):
    _load(monkeypatch, "ktp_mysql_ro.py")._ssh_exec_factory()
    _assert_pinned(hosts.calls, "192.0.2.10")
    assert hosts.calls[0][1]["key_filename"].endswith("id_data")


def test_the_tick_arm_connects_under_the_pinned_policy(hosts, monkeypatch):
    tick = _load(monkeypatch, "tick-ab-arm.py")
    monkeypatch.setattr(tick, "GameHostIO", lambda client: client)
    tick._connect_game("denver")
    _assert_pinned(hosts.calls, "192.0.2.20")


def test_the_archive_push_connects_under_the_pinned_policy(hosts, tmp_path, monkeypatch):
    push = _load(monkeypatch, "push-offsite-archive.py")
    src = tmp_path / "a.tar"
    src.write_bytes(b"x")
    monkeypatch.setattr(sys, "argv", ["push-offsite-archive.py", "denver-root", str(src)])
    with pytest.raises(RuntimeError, match="stop after connecting"):
        push.main()
    _assert_pinned(hosts.calls, "192.0.2.20")


def test_an_entry_with_no_credential_is_refused(hosts, monkeypatch):
    conn = _load(monkeypatch, "ktp_hosts_connect.py")
    with pytest.raises(RuntimeError, match="neither a key nor a password"):
        conn.connect("bare")
    assert hosts.calls == []


def test_a_missing_ktp_hosts_names_the_variable_to_set(ssh, tmp_path, monkeypatch):
    monkeypatch.setenv("KTP_HOSTS_DIR", str(tmp_path / "nowhere"))
    with pytest.raises(ImportError, match="KTP_HOSTS_DIR"):
        _load(monkeypatch, "ktp_hosts_connect.py").load()


def test_no_script_defaults_to_one_persons_drive():
    # The drive is split so this file is not its own hit.
    personal = "N:" + "/Nein_"
    offenders = [p.name for p in sorted(SCRIPTS.glob("*.py"))
                 if any(personal in ln.replace("\\", "/") and "environ" in ln
                        for ln in p.read_text(encoding="utf-8").splitlines())]
    assert offenders == []
