"""hltv-api /command accepts only the recording verbs, one line, a bounded body.

It writes straight to the HLTV console, so an authenticated request carrying
`exec`, `quit`, a password change or a second line was a console session. These
drive the real handler over a loopback socket with a temp pipe directory; a
refused request is answered before any pipe is touched.
"""
import http.client
import importlib.util
import json
import threading
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "hltv-api.py.example"
KEY = "test-key-not-a-real-one"


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("HLTV_API_KEY", KEY)
    # A .example suffix has no loader of its own.
    loader = SourceFileLoader("_hltv_api_under_test", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "PIPE_DIR", str(tmp_path))
    return mod


@pytest.fixture
def server(api):
    srv = api.ThreadingHTTPServer(("127.0.0.1", 0), api.HLTVHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _post(port, body, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"X-Auth-Key": KEY}
    h.update(headers or {})
    if isinstance(body, dict):
        body = json.dumps(body)
    c.request("POST", "/hltv/27020/command", body=body, headers=h)
    r = c.getresponse()
    data = json.loads(r.read() or b"{}")
    c.close()
    return r.status, data


@pytest.mark.parametrize("raw,expected", [
    ("record ktp_demo-1.ATL1", "record ktp_demo-1.ATL1"),
    ("  stoprecording ", "stoprecording"),
])
def test_the_recording_verbs_pass(api, raw, expected):
    assert api.validate_command(raw) == (expected, None)


@pytest.mark.parametrize("raw", [
    "exec server.cfg", "quit", "adminpassword x", "connect 192.0.2.1:27015",
    "record", "record a b", "record ../x", "record a;quit", "stoprecording now",
    "record a\nquit", "record a\rquit", "stoprecording\n", "record a\x00", "",
])
def test_everything_else_is_refused(api, raw):
    command, why = api.validate_command(raw)
    assert command is None and why


def test_an_allowed_command_reaches_the_pipe_step(server):
    # No FIFO in the temp dir, so passing validation shows up as "Pipe not found".
    status, data = _post(server, {"command": "stoprecording"})
    assert status == 500 and "Pipe not found" in data["error"]


def test_a_refused_verb_is_400_before_the_pipe(server):
    status, data = _post(server, {"command": "quit"})
    assert status == 400 and data["error"] == "Command not allowed"


def test_a_second_line_is_400(server):
    status, data = _post(server, {"command": "stoprecording\nquit"})
    assert status == 400 and "single line" in data["error"]


def test_an_oversized_body_is_413(server):
    status, _ = _post(server, {"command": "stoprecording", "pad": "x" * 5000})
    assert status == 413


def test_a_bad_content_length_is_400(server):
    c = http.client.HTTPConnection("127.0.0.1", server, timeout=10)
    c.putrequest("POST", "/hltv/27020/command")
    c.putheader("X-Auth-Key", KEY)
    c.putheader("Content-Length", "abc")
    c.endheaders()
    r = c.getresponse()
    assert r.status == 400
    assert json.loads(r.read())["error"] == "Invalid Content-Length"
    c.close()


def test_auth_still_comes_first(server):
    status, _ = _post(server, {"command": "stoprecording"}, headers={"X-Auth-Key": "wrong"})
    assert status == 401
