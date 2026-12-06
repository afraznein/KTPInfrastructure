"""Pinned SSH host keys: the shared policy every fleet script connects through."""
import base64
import importlib.util
import io
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts" / "ktp_hostkeys.py"


def _load(name="ktp_hostkeys_under_test"):
    spec = importlib.util.spec_from_file_location(name, HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def hk(monkeypatch):
    monkeypatch.delenv("KTP_HOSTKEY_MODE", raising=False)
    monkeypatch.delenv("KTP_HOSTKEY_OVERRIDE", raising=False)
    return _load()


class FakeKey:
    def __init__(self, blob, name="ssh-ed25519"):
        self._blob, self._name = blob, name

    def get_name(self):
        return self._name

    def asbytes(self):
        return self._blob


class FakeTransport:
    def __init__(self, addr):
        self._addr = addr

    def getpeername(self):
        return (self._addr, 22)


class FakeClient:
    def __init__(self, addr=None):
        self._addr = addr

    def get_transport(self):
        if self._addr is None:
            raise AttributeError("no transport")
        return FakeTransport(self._addr)


GOOD = b"pinned-test-key"
BAD = b"some-other-key"


@pytest.fixture
def pinned(hk, monkeypatch):
    monkeypatch.setitem(hk.PINS, "192.0.2.10", ("testhost", hk.fingerprint(GOOD)))
    return hk


def _run(hk, client, hostname, key, mode=None):
    out = io.StringIO()
    hk.PinnedHostKeyPolicy(mode, stream=out).missing_host_key(client, hostname, key)
    return out.getvalue()


def test_real_pin_table_is_well_formed(hk):
    assert {label for label, _ in hk.PINS.values()} == {
        "atlanta", "dallas", "denver", "newyork", "chicago", "data"}
    for address, (label, fp) in hk.PINS.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+\.\d+", address), address
        assert fp.startswith("SHA256:"), label
        raw = base64.b64decode(fp[len("SHA256:"):] + "=")
        assert len(raw) == 32, label


def test_fingerprint_matches_openssh_format(hk):
    blob = b"abc"
    expected = "SHA256:" + base64.b64encode(
        __import__("hashlib").sha256(blob).digest()).decode().rstrip("=")
    assert hk.fingerprint(blob) == expected


def _refused(hk, client, hostname, key, mode=None):
    out = io.StringIO()
    with pytest.raises(hk.HostKeyRejected) as exc:
        hk.PinnedHostKeyPolicy(mode, stream=out).missing_host_key(client, hostname, key)
    return out.getvalue(), str(exc.value)


def test_default_is_reject(hk):
    assert hk.mode() == "reject"


@pytest.mark.parametrize("raw", ["warn", "WARN", "off", "accept"])
def test_the_retired_mode_switch_cannot_downgrade(pinned, monkeypatch, raw):
    monkeypatch.setenv("KTP_HOSTKEY_MODE", raw)
    assert pinned.mode() == "reject"
    out, _ = _refused(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD))
    assert "action=refused" in out


def test_retired_warn_mode_says_so_in_the_refusal(pinned, monkeypatch):
    monkeypatch.setenv("KTP_HOSTKEY_MODE", "warn")
    _, msg = _refused(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD))
    assert "KTP_HOSTKEY_MODE=warn-is-retired" in msg


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_an_empty_override_reason_does_not_override(pinned, monkeypatch, raw):
    monkeypatch.setenv("KTP_HOSTKEY_OVERRIDE", raw)
    assert pinned.mode() == "reject"
    _refused(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD))


@pytest.mark.parametrize("mode_arg", [None, "reject", "warn", "wran"])
def test_pinned_match_is_silent(pinned, mode_arg):
    assert _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(GOOD), mode_arg) == ""


def test_mismatch_is_refused_by_default_and_names_both_fingerprints(pinned):
    out, msg = _refused(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD))
    line = out.splitlines()[0]
    assert line == msg
    assert line.startswith("KTP_HOSTKEY_MISMATCH ")
    assert "host=testhost" in line and "addr=192.0.2.10" in line
    assert pinned.fingerprint(GOOD) in line and pinned.fingerprint(BAD) in line
    assert line.endswith("mode=reject action=refused")
    assert "KTP_HOSTKEY_OVERRIDE" in out  # the refusal names the way out


@pytest.mark.parametrize("mode_arg", ["warn", "wran", "connect"])
def test_a_mode_argument_other_than_override_rejects(pinned, mode_arg):
    _refused(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD), mode_arg)


def test_wrong_key_type_at_a_pinned_host_is_refused(pinned):
    out, _ = _refused(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(GOOD, "ssh-rsa"))
    assert out.startswith("KTP_HOSTKEY_MISMATCH ")
    assert "presented=ssh-rsa" in out


def test_unknown_host_is_refused_by_default(pinned):
    out, msg = _refused(pinned, FakeClient("198.51.100.7"), "198.51.100.7", FakeKey(BAD))
    assert msg.startswith("KTP_HOSTKEY_UNKNOWN ")
    assert "addr=198.51.100.7" in msg and "pinned=none" in msg
    assert pinned.fingerprint(BAD) in msg


def test_override_connects_and_still_prints_the_full_refusal(pinned, monkeypatch):
    monkeypatch.setenv("KTP_HOSTKEY_OVERRIDE", "  data server rebuilt, ticket 42 ")
    assert pinned.mode() == "override"
    out = _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD))
    refusal, overridden = out.splitlines()
    assert refusal.startswith("KTP_HOSTKEY_MISMATCH ") and "action=refused" in refusal
    assert pinned.fingerprint(GOOD) in refusal and pinned.fingerprint(BAD) in refusal
    assert overridden.startswith("KTP_HOSTKEY_OVERRIDDEN addr=192.0.2.10 ")
    assert 'reason="data server rebuilt, ticket 42"' in overridden
    assert "NOT verified" in overridden


def test_override_covers_an_unknown_host_the_same_way(pinned, monkeypatch):
    monkeypatch.setenv("KTP_HOSTKEY_OVERRIDE", "venue box, fingerprint read off its console")
    out = _run(pinned, FakeClient("198.51.100.7"), "198.51.100.7", FakeKey(BAD))
    assert out.startswith("KTP_HOSTKEY_UNKNOWN ") and "KTP_HOSTKEY_OVERRIDDEN" in out


def test_override_is_silent_when_the_key_matches(pinned, monkeypatch):
    monkeypatch.setenv("KTP_HOSTKEY_OVERRIDE", "unused")
    assert _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(GOOD)) == ""


def test_dns_name_resolves_to_its_pin_through_the_peer_address(pinned):
    assert _run(pinned, FakeClient("192.0.2.10"), "box.example", FakeKey(GOOD)) == ""
    out, _ = _refused(pinned, FakeClient("192.0.2.10"), "box.example", FakeKey(BAD))
    assert "host=testhost" in out


def test_bracketed_port_hostname_without_a_transport(pinned):
    assert _run(pinned, FakeClient(None), "[192.0.2.10]:2222", FakeKey(GOOD)) == ""


def _real_paramiko(monkeypatch):
    # other tests in this directory leave a stub module under this name
    if not getattr(sys.modules.get("paramiko"), "__file__", None):
        monkeypatch.delitem(sys.modules, "paramiko", raising=False)
    return pytest.importorskip("paramiko")


def test_policy_lands_on_a_real_paramiko_client(hk, monkeypatch):
    paramiko = _real_paramiko(monkeypatch)
    mod = _load("ktp_hostkeys_real_paramiko")
    assert issubclass(mod.HostKeyRejected, paramiko.SSHException)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(mod.pinned_host_key_policy())
    assert isinstance(client._policy, mod.PinnedHostKeyPolicy)


def _loopback_server(paramiko, host_key):
    """One-shot SSH server on 127.0.0.1 that accepts any password."""
    lsock = socket.socket()
    lsock.bind(("127.0.0.1", 0))
    lsock.listen(1)

    class Server(paramiko.ServerInterface):
        def check_auth_password(self, username, password):
            return paramiko.AUTH_SUCCESSFUL

        def get_allowed_auths(self, username):
            return "password"

    def serve():
        try:
            conn, _ = lsock.accept()
            t = paramiko.Transport(conn)
            t.add_server_key(host_key)
            t.start_server(server=Server())
            t.accept(5)
            t.join(5)
        except Exception:
            pass
        finally:
            lsock.close()

    threading.Thread(target=serve, daemon=True).start()
    return lsock.getsockname()[1]


def _connect(paramiko, mod, port):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(mod.pinned_host_key_policy())
    try:
        client.connect("127.0.0.1", port=port, username="u", password="p",
                       timeout=10, allow_agent=False, look_for_keys=False)
        return client.get_transport().is_authenticated()
    finally:
        client.close()


def test_end_to_end_default_refuses_override_connects_pin_connects(monkeypatch, capsys):
    paramiko = _real_paramiko(monkeypatch)
    monkeypatch.delenv("KTP_HOSTKEY_MODE", raising=False)
    monkeypatch.delenv("KTP_HOSTKEY_OVERRIDE", raising=False)
    mod = _load("ktp_hostkeys_e2e")
    key = paramiko.RSAKey.generate(1024)
    monkeypatch.setitem(mod.PINS, "127.0.0.1", ("loopback", "SHA256:" + "A" * 43))

    with pytest.raises(mod.HostKeyRejected):
        _connect(paramiko, mod, _loopback_server(paramiko, key))
    err = capsys.readouterr().err
    assert "KTP_HOSTKEY_MISMATCH host=loopback" in err and "action=refused" in err
    assert mod.fingerprint(key.asbytes()) in err

    monkeypatch.setenv("KTP_HOSTKEY_MODE", "warn")
    with pytest.raises(mod.HostKeyRejected):
        _connect(paramiko, mod, _loopback_server(paramiko, key))
    capsys.readouterr()

    monkeypatch.setenv("KTP_HOSTKEY_OVERRIDE", "loopback test")
    assert _connect(paramiko, mod, _loopback_server(paramiko, key)) is True
    err = capsys.readouterr().err
    assert "KTP_HOSTKEY_MISMATCH host=loopback" in err
    assert 'KTP_HOSTKEY_OVERRIDDEN addr=127.0.0.1 reason="loopback test"' in err

    monkeypatch.delenv("KTP_HOSTKEY_OVERRIDE")
    monkeypatch.setitem(mod.PINS, "127.0.0.1", ("loopback", mod.fingerprint(key.asbytes())))
    # RSA is a wrong type for a real pin; let this one through to prove a match connects.
    monkeypatch.setattr(mod, "PINNED_KEY_TYPE", key.get_name())
    assert _connect(paramiko, mod, _loopback_server(paramiko, key)) is True
    assert "KTP_HOSTKEY" not in capsys.readouterr().err


def _ed25519_blob(paramiko, seed):
    m = paramiko.Message()
    m.add_string("ssh-ed25519")
    m.add_string(seed * 32)
    return paramiko.Ed25519Key(data=m.asbytes()).asbytes()


def test_check_known_hosts_match_mismatch_absent_and_hashed(tmp_path, monkeypatch, capsys):
    paramiko = _real_paramiko(monkeypatch)
    mod = _load("ktp_hostkeys_kh")
    good, bad = _ed25519_blob(paramiko, b"\x01"), _ed25519_blob(paramiko, b"\x02")
    monkeypatch.setattr(mod, "PINS", {
        "192.0.2.10": ("one", mod.fingerprint(good)),
        "192.0.2.11": ("two", mod.fingerprint(good)),
        "192.0.2.12": ("three", mod.fingerprint(good)),
    })
    hashed = paramiko.HostKeys.hash_host("192.0.2.11")
    kh = tmp_path / "known_hosts"
    kh.write_text("192.0.2.10 ssh-ed25519 %s\n%s ssh-ed25519 %s\n" % (
        base64.b64encode(good).decode(), hashed, base64.b64encode(bad).decode()))

    assert mod.check_known_hosts([str(kh)]) == 1
    out = capsys.readouterr().out
    assert re.search(r"^one\s+192\.0\.2\.10\s+match", out, re.M)
    assert "KTP_HOSTKEY_MISMATCH host=two addr=192.0.2.11" in out
    assert mod.fingerprint(bad) in out
    assert re.search(r"^three\s+192\.0\.2\.12\s+absent", out, re.M)

    kh.write_text("192.0.2.10 ssh-ed25519 %s\n" % base64.b64encode(good).decode())
    assert mod.check_known_hosts([str(kh)]) == 0
    assert mod.check_known_hosts([str(tmp_path / "missing")]) == 2


def test_no_script_auto_accepts_host_keys():
    """Every fleet script connects through the pinned policy, never AutoAddPolicy."""
    bad, routed = [], []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT).as_posix()
        if (not path.is_file() or rel.startswith((".git/", "tests/", "build/"))
                or "node_modules" in rel
                or not (rel.endswith(".py") or rel.endswith(".py.example"))):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if rel == "scripts/ktp_hostkeys.py":
            continue
        for m in re.finditer(r"AutoAddPolicy|WarningPolicy|set_missing_host_key_policy\(([^)]*)\)", text):
            if m.group(0) in ("AutoAddPolicy", "WarningPolicy"):
                bad.append(rel)
            elif not m.group(1).startswith(("pinned_host_key_policy(", "paramiko.RejectPolicy(")):
                bad.append("%s: %s" % (rel, m.group(0)))
            else:
                routed.append(rel)
    assert not bad, bad
    assert len(set(routed)) > 20  # positive control: the scan reaches the callers


# ── config/known_hosts.fleet: the same pins, for ssh/scp/rsync ──────────────
KNOWN_HOSTS_FLEET = ROOT / "config" / "known_hosts.fleet"


def _fleet_file_entries():
    entries = []
    for raw in KNOWN_HOSTS_FLEET.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        hosts, key_type, blob = raw.split()[:3]
        entries.append((hosts.split(","), key_type, base64.b64decode(blob)))
    return entries


def test_known_hosts_fleet_is_lf_only():
    assert b"\r" not in KNOWN_HOSTS_FLEET.read_bytes()


def test_known_hosts_fleet_carries_exactly_the_pinned_keys(hk):
    entries = _fleet_file_entries()
    assert len(entries) == len(hk.PINS)  # one line per pinned host, no extras
    seen = set()
    for hosts, key_type, blob in entries:
        address = hosts[0]
        assert address in hk.PINS, "%s is in known_hosts.fleet but not pinned" % address
        assert key_type == hk.PINNED_KEY_TYPE
        assert hk.fingerprint(blob) == hk.PINS[address][1], hk.PINS[address][0]
        seen.add(address)
    assert seen == set(hk.PINS)


def test_known_hosts_fleet_passes_the_helpers_own_check(monkeypatch, capsys):
    _real_paramiko(monkeypatch)
    mod = _load("ktp_hostkeys_fleet_file")
    assert mod.check_known_hosts([str(KNOWN_HOSTS_FLEET)]) == 0
    out = capsys.readouterr().out
    assert out.count(" match ") == len(mod.PINS) and "absent" not in out


# Shell and subprocess callers that ssh/scp/rsync to a pinned host.
FLEET_SHELL_CALLERS = (
    "provision/deploy-lan-web.sh",
    "scripts/assemble_daemon_tree.sh",
    "scripts/mmr/division_fit.py",
    "scripts/mmr/momentum_fetch.py",
)


@pytest.mark.parametrize("rel", FLEET_SHELL_CALLERS)
def test_fleet_bound_shell_callers_check_against_the_fleet_file(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert "StrictHostKeyChecking=yes" in text and "known_hosts.fleet" in text
    assert "UserKnownHostsFile" in text


def test_no_repo_script_turns_host_key_checking_off():
    hits = []
    for path in list((ROOT / "scripts").rglob("*")) + list((ROOT / "provision").rglob("*")):
        if not path.is_file() or path.suffix in (".md", ".pyc"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"StrictHostKeyChecking[= ]+no\b|UserKnownHostsFile[= ]+/dev/null", text):
            hits.append(path.relative_to(ROOT).as_posix())
    assert not hits, hits


def _openssh():
    exe = shutil.which("ssh")
    if not exe:
        pytest.skip("no ssh client")
    return exe


def _ssh_strict(exe, port, known_hosts, empty):
    p = subprocess.run(
        [exe, "-F", empty.as_posix(), "-p", str(port), "-o", "BatchMode=yes",
         "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=yes",
         "-o", "UserKnownHostsFile=%s" % pathlib.Path(known_hosts).as_posix(),
         "-o", "GlobalKnownHostsFile=%s" % empty.as_posix(),
         "-o", "PreferredAuthentications=password", "u@127.0.0.1", "true"],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return p.stderr


def test_openssh_with_the_fleet_options_refuses_an_unpinned_host(monkeypatch, tmp_path):
    """What the shell callers rely on: strict checking against a file without this
    host refuses it, and the same file with its key gets past the host-key step."""
    exe = _openssh()
    paramiko = _real_paramiko(monkeypatch)
    key = paramiko.RSAKey.generate(2048)
    empty = tmp_path / "empty"
    empty.write_text("")
    err = _ssh_strict(exe, _loopback_server(paramiko, key), KNOWN_HOSTS_FLEET, empty)
    assert "Host key verification failed" in err, err

    kh = tmp_path / "kh"
    port = _loopback_server(paramiko, key)
    kh.write_text("[127.0.0.1]:%d %s %s\n" % (port, key.get_name(), key.get_base64()))
    err = _ssh_strict(exe, port, kh, empty)
    assert "Host key verification failed" not in err, err
    assert "Permission denied" in err, err  # got as far as auth, which BatchMode then fails
