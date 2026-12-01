"""The running poller end to end: streaks across runs, exit codes, the push."""

import http.server
import json
import os
import sys
import threading

import pytest

from app import poller as P
from app.a2s import A2SError, ServerInfo
from app.hostname import parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import run_poller  # noqa: E402

INST = [P.Instance("Atlanta", "Atlanta 1", "10.9.8.7", 27015),
        P.Instance("Atlanta", "Atlanta 2", "10.9.8.7", 27016)]


@pytest.fixture(autouse=True)
def fresh_streaks(monkeypatch):
    monkeypatch.setattr(P, "_streaks", {})
    monkeypatch.setattr(P, "fleet", lambda: list(INST))
    monkeypatch.setattr(P, "fetch_hud", lambda *a, **k: {})
    monkeypatch.setattr(P, "query_players", lambda *a, **k: [])


def dead_second(ip, port, timeout):
    if port == 27016:
        raise A2SError("timeout")
    return ServerInfo("KTP - Atlanta 1", "dod_anzio", 3, 13, 0)


def run(monkeypatch, tmp_path, *extra, secret="s3cret", push=None):
    """One process-equivalent run: streak memory cleared, argv set, exit code back."""
    P._streaks.clear()
    pushed = []

    def fake_push(doc, url, sec, timeout=P.PUSH_TIMEOUT):
        pushed.append(doc)
        return push if push is not None else (True, "HTTP 200")

    monkeypatch.setattr(P, "push_public", fake_push)
    if secret is None:
        monkeypatch.delenv("SUPPORT_PUSH_SECRET", raising=False)
    else:
        monkeypatch.setenv("SUPPORT_PUSH_SECRET", secret)
    argv = ["run_poller.py",
            "--public", str(tmp_path / "public.json"),
            "--detail", str(tmp_path / "detail.json"),
            "--push-stamp", str(tmp_path / "last-push"),
            "--push-url", "https://example.invalid/ingest", *extra]
    monkeypatch.setattr(sys, "argv", argv)
    return run_poller.main(), pushed


def test_a_dead_server_reads_down_after_three_runs(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)
    states = []
    for _ in range(P.DOWN_AFTER):
        rc, pushed = run(monkeypatch, tmp_path)
        assert rc == 0
        states.append(pushed[0]["servers"][1]["up"])
    assert states == [True] * (P.DOWN_AFTER - 1) + [False]
    detail = json.loads((tmp_path / "detail.json").read_text())
    assert detail["servers"][1]["consecutive_misses"] == P.DOWN_AFTER
    assert pushed[0]["servers"][0]["up"] is True, "control: the live server stays up"


def test_a_reply_resets_the_streak(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)
    run(monkeypatch, tmp_path)
    run(monkeypatch, tmp_path)
    monkeypatch.setattr(P, "query", lambda ip, port, t: ServerInfo("KTP - Atlanta 2", "dod_anzio", 1, 13, 0))
    rc, _ = run(monkeypatch, tmp_path)
    assert rc == 0
    detail = json.loads((tmp_path / "detail.json").read_text())
    assert [s["consecutive_misses"] for s in detail["servers"]] == [0, 0]


def test_an_unreadable_previous_detail_starts_from_zero(tmp_path):
    bad = tmp_path / "detail.json"
    bad.write_text("{not json")
    P.load_streaks(str(bad))
    P.load_streaks(str(tmp_path / "absent.json"))
    assert P._streaks == {}


def test_a_missing_push_secret_exits_8(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)
    rc, pushed = run(monkeypatch, tmp_path, secret=None)
    assert rc == 8 and pushed == []
    assert not (tmp_path / "last-push").exists()


def test_no_push_flag_is_still_a_clean_run(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)
    rc, pushed = run(monkeypatch, tmp_path, "--no-push", secret=None)
    assert rc == 0 and pushed == []


def test_a_failed_push_exits_8_and_writes_no_stamp(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)
    rc, _ = run(monkeypatch, tmp_path, push=(False, "HTTP 401"))
    assert rc == 8
    assert not (tmp_path / "last-push").exists()


def test_a_good_push_writes_the_stamp(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)
    rc, _ = run(monkeypatch, tmp_path)
    assert rc == 0
    assert int((tmp_path / "last-push").read_text().strip()) > 0


def test_a_failed_write_still_pushes(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "query", dead_second)

    def no_disk(*a, **k):
        raise OSError("No space left on device")

    monkeypatch.setattr(P, "write_atomic", no_disk)
    rc, pushed = run(monkeypatch, tmp_path)
    assert rc == 1
    assert len(pushed) == 1, "the push does not depend on the local write"


class _Handler(http.server.BaseHTTPRequestHandler):
    hits = []

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.hits.append(("POST", self.path, self.headers.get("x-internal-status")))
        self.send_response(302)
        self.send_header("Location", "/elsewhere")
        self.end_headers()

    def do_GET(self):
        self.hits.append(("GET", self.path, self.headers.get("x-internal-status")))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def test_push_does_not_follow_a_redirect():
    _Handler.hits = []
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        ok, why = P.push_public({"x": 1}, f"http://127.0.0.1:{srv.server_port}/ingest", "s3cret", timeout=5)
    finally:
        srv.shutdown()
    assert (ok, why) == (False, "HTTP 302")
    assert _Handler.hits == [("POST", "/ingest", "s3cret")], "the redirect target was never asked"


@pytest.mark.parametrize("state", ["PRACTICE", "WARMUP", "PRE-MATCH"])
def test_bare_suffix_states_keep_the_base(state):
    name = parse(f"KTP - Atlanta 1 - {state}")
    assert (name.base, name.match_type, name.state) == ("KTP - Atlanta 1", state, state)
