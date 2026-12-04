"""hltv-api accepts a previous key only while one is set, and says which key matched.

A rotation is judged finished when key=previous stops appearing in the log, so
the log line has to name the key without carrying it. An empty previous key must
accept nothing: an empty compare matches a request that sent no header at all.
"""
import http.client
import importlib.util
import json
import threading
import types
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "hltv-api.py.example"
KEY = "test-current-key-not-real"
OLD = "test-previous-key-not-real"


def _load(monkeypatch, previous):
    monkeypatch.setenv("HLTV_API_KEY", KEY)
    if previous is None:
        monkeypatch.delenv("HLTV_API_KEY_PREVIOUS", raising=False)
    else:
        monkeypatch.setenv("HLTV_API_KEY_PREVIOUS", previous)
    loader = SourceFileLoader("_hltv_api_key_window", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod._parse_state = lambda port: {"recording": False}
    return mod


@pytest.fixture
def make_server(monkeypatch):
    servers = []

    def start(previous):
        mod = _load(monkeypatch, previous)
        srv = mod.ThreadingHTTPServer(("127.0.0.1", 0), mod.HLTVHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return mod, srv.server_address[1]

    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def _req(port, method, path, headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, headers=headers)
    r = c.getresponse()
    body = json.loads(r.read() or b"{}")
    c.close()
    return r.status, body


def _state(port, key=None):
    headers = {} if key is None else {"X-Auth-Key": key}
    return _req(port, "GET", "/hltv/27020/state", headers)[0]


def test_current_key_is_accepted_with_no_window(make_server):
    _, port = make_server(None)
    assert _state(port, KEY) == 200


def test_previous_key_is_refused_while_no_window_is_open(make_server):
    _, port = make_server(None)
    assert _state(port, OLD) == 401


def test_previous_key_is_accepted_while_the_window_is_open(make_server):
    _, port = make_server(OLD)
    assert _state(port, OLD) == 200
    assert _state(port, KEY) == 200


def test_an_empty_previous_key_accepts_a_missing_or_empty_header_never(make_server):
    _, port = make_server("")
    assert _state(port) == 401
    assert _state(port, "") == 401


def test_a_wrong_key_is_refused_while_the_window_is_open(make_server):
    _, port = make_server(OLD)
    assert _state(port, "nope") == 401
    assert _state(port) == 401


def test_previous_equal_to_current_is_ignored(monkeypatch):
    mod = _load(monkeypatch, KEY)
    assert mod.PREVIOUS_AUTH_KEY == ""
    assert mod.match_key(KEY) == "current"


@pytest.mark.parametrize("presented,expected", [
    (KEY, "current"), (OLD, "previous"), ("", None), ("x", None),
    ("\udcffé", None),
])
def test_match_key_names_the_key(monkeypatch, presented, expected):
    mod = _load(monkeypatch, OLD)
    assert mod.match_key(presented) == expected


def test_the_log_names_the_key_without_carrying_it(make_server, capsys):
    _, port = make_server(OLD)
    _state(port, OLD)
    _state(port, KEY)
    _state(port, "nope")
    out = capsys.readouterr().out
    assert "key=previous" in out
    assert "key=current" in out
    assert "key=none" in out
    assert OLD not in out and KEY not in out


@pytest.mark.parametrize("raw,expected", [
    ("", "-"),
    ("afraznein#218890328273321984", "afraznein#218890328273321984"),
    ("  bob#1  ", "bob#1"),
    ("a\tb\x7fcé", "a?b?c?"),
    ("x" * 200, "x" * 64 + "..."),
])
def test_sanitize_actor(monkeypatch, raw, expected):
    mod = _load(monkeypatch, None)
    assert mod.sanitize_actor(raw) == expected


class _Done:
    returncode = 0
    stderr = ""


def _fake_systemctl(monkeypatch, mod, calls):
    import subprocess
    monkeypatch.setattr(mod, "subprocess", types.SimpleNamespace(
        run=lambda *a, **k: calls.append(a) or _Done(),
        TimeoutExpired=subprocess.TimeoutExpired))


def test_restart_logs_the_actor_and_key(make_server, monkeypatch, capsys):
    mod, port = make_server(OLD)
    calls = []
    _fake_systemctl(monkeypatch, mod, calls)
    status, _ = _req(port, "POST", "/hltv/27020/restart",
                     {"X-Auth-Key": OLD, "X-Admin-Actor": "bob#42"})
    assert status == 200 and calls
    out = capsys.readouterr().out
    assert "actor=bob#42?" in out
    assert "key=previous" in out
    assert OLD not in out


def test_restart_without_an_actor_logs_a_dash(make_server, monkeypatch, capsys):
    mod, port = make_server(None)
    _fake_systemctl(monkeypatch, mod, [])
    status, _ = _req(port, "POST", "/hltv/27020/restart", {"X-Auth-Key": KEY})
    assert status == 200
    assert "actor=-" in capsys.readouterr().out


def test_a_request_line_cannot_forge_the_rotation_marker(make_server, capsys):
    """The rotation waits for `key=previous` to stop appearing; a caller could print it."""
    _, port = make_server(None)
    _req(port, "GET", "/hltv/27020/state?key=previous", {})
    out = capsys.readouterr().out
    assert "key=previous" not in out
    assert "key:previous" in out, "control: the request line is still logged"
