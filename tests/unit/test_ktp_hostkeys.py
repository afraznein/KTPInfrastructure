"""Pinned SSH host keys: the shared policy every fleet script connects through."""
import base64
import importlib.util
import io
import os
import pathlib
import re
import socket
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


def test_default_mode_is_warn(hk):
    assert hk.mode() == "warn"


@pytest.mark.parametrize("raw,want", [("warn", "warn"), ("REJECT", "reject"),
                                      ("wran", "reject"), ("off", "reject")])
def test_mode_env_fails_closed_on_unknown_values(hk, monkeypatch, raw, want):
    monkeypatch.setenv("KTP_HOSTKEY_MODE", raw)
    assert hk.mode() == want


def test_pinned_match_is_silent(pinned):
    assert _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(GOOD)) == ""
    assert _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(GOOD), "reject") == ""


def test_mismatch_warns_with_host_and_both_fingerprints_and_connects(pinned):
    line = _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD))
    assert line.startswith("KTP_HOSTKEY_MISMATCH ")
    assert "host=testhost" in line and "addr=192.0.2.10" in line
    assert pinned.fingerprint(GOOD) in line and pinned.fingerprint(BAD) in line
    assert "action=connected-anyway" in line


def test_mismatch_refuses_in_reject_mode(pinned):
    with pytest.raises(pinned.HostKeyRejected) as exc:
        _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(BAD), "reject")
    assert "KTP_HOSTKEY_MISMATCH" in str(exc.value)


def test_wrong_key_type_at_a_pinned_host_is_a_mismatch(pinned):
    line = _run(pinned, FakeClient("192.0.2.10"), "192.0.2.10", FakeKey(GOOD, "ssh-rsa"))
    assert line.startswith("KTP_HOSTKEY_MISMATCH ")
    assert "presented=ssh-rsa" in line


def test_unknown_host_warns(pinned):
    line = _run(pinned, FakeClient("198.51.100.7"), "198.51.100.7", FakeKey(BAD))
    assert line.startswith("KTP_HOSTKEY_UNKNOWN ")
    assert "addr=198.51.100.7" in line and "pinned=none" in line
    assert pinned.fingerprint(BAD) in line


def test_unknown_host_refuses_in_reject_mode(pinned):
    with pytest.raises(pinned.HostKeyRejected):
        _run(pinned, FakeClient("198.51.100.7"), "198.51.100.7", FakeKey(BAD), "reject")


def test_dns_name_resolves_to_its_pin_through_the_peer_address(pinned):
    assert _run(pinned, FakeClient("192.0.2.10"), "box.example", FakeKey(GOOD)) == ""
    line = _run(pinned, FakeClient("192.0.2.10"), "box.example", FakeKey(BAD))
    assert "host=testhost" in line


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


def test_end_to_end_warn_connects_and_reject_refuses(monkeypatch, capsys):
    paramiko = _real_paramiko(monkeypatch)
    mod = _load("ktp_hostkeys_e2e")
    key = paramiko.RSAKey.generate(1024)
    monkeypatch.setitem(mod.PINS, "127.0.0.1", ("loopback", "SHA256:" + "A" * 43))

    monkeypatch.setenv("KTP_HOSTKEY_MODE", "warn")
    assert _connect(paramiko, mod, _loopback_server(paramiko, key)) is True
    err = capsys.readouterr().err
    assert "KTP_HOSTKEY_MISMATCH host=loopback" in err
    assert mod.fingerprint(key.asbytes()) in err

    monkeypatch.setenv("KTP_HOSTKEY_MODE", "reject")
    with pytest.raises(mod.HostKeyRejected):
        _connect(paramiko, mod, _loopback_server(paramiko, key))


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
