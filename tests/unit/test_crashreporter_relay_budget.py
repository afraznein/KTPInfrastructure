"""How the crashreporter reads a relay answer it may not have waited for.

The relay used to hold a rate-limited post for up to 30 s while this daemon
gave up at 15 s. The daemon logged a failure and wrote `discord_posted: false`,
the relay then posted anyway, and the next safety scan posted the same crash
again, @here included, up to five times.

Now the daemon tells the relay how long it will wait (`X-Relay-Budget-Ms`), so a
rate limit comes back as a 429 it can still read and resend after. A timeout
after the request went out, or a 502/504 that says the message may have posted,
is recorded as `delivery: "unknown"` and never resent.

Nothing here reaches a network; `requests` is replaced with a fake.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DAEMON = REPO / "monitoring" / "crashreporter" / "report_core.py"
CORE_NAME = "core.hlds_linux.4242.1790000000"


class FakeRequests(types.SimpleNamespace):
    """Real requests' exception tree, as far as the daemon catches it."""

    def __init__(self):
        exc = type("RequestException", (Exception,), {})
        conn = type("ConnectionError", (exc,), {})
        timeout = type("Timeout", (exc,), {})
        connect_timeout = type("ConnectTimeout", (conn, timeout), {})
        read_timeout = type("ReadTimeout", (timeout,), {})
        super().__init__(RequestException=exc, ConnectionError=conn, Timeout=timeout,
                         ConnectTimeout=connect_timeout, ReadTimeout=read_timeout)
        self.calls = []
        self.answer = None

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.headers = headers or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


def load_daemon():
    if "requests" not in sys.modules:
        stub = types.ModuleType("requests")
        stub.RequestException = type("RequestException", (Exception,), {})
        stub.post = lambda *a, **k: None
        sys.modules["requests"] = stub
    spec = importlib.util.spec_from_file_location("ktp_report_core_budget", DAEMON)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def daemon(monkeypatch):
    mod = load_daemon()
    fake = FakeRequests()
    monkeypatch.setattr(mod, "requests", fake)
    return mod, fake


CFG = {"RELAY_URL": "https://relay.invalid/reply", "RELAY_SECRET": "x",
       "CRASHES_CHANNEL_ID": "1", "KTP_REGION": "ATL"}


def test_the_post_carries_a_budget_below_its_own_timeout(daemon):
    mod, fake = daemon
    fake.answer = Resp(200, {"id": "1"})
    assert mod.post_to_discord(CFG, {}, ping_here=False) == (mod.POSTED, None)
    call = fake.calls[0]
    budget_ms = int(call["headers"]["X-Relay-Budget-Ms"])
    assert 0 < budget_ms < call["timeout"] * 1000


def test_a_429_is_a_failure_with_the_relays_retry_after(daemon):
    mod, fake = daemon
    fake.answer = Resp(429, {"error": "rate_limited", "retry_after": 6}, {"Retry-After": "6"})
    assert mod.post_to_discord(CFG, {}, ping_here=True) == (mod.FAILED, 6.0)


def test_a_429_without_a_header_falls_back_to_the_body(daemon):
    mod, fake = daemon
    fake.answer = Resp(429, {"error": "rate_limited", "retry_after": 2.5})
    assert mod.post_to_discord(CFG, {}, ping_here=False) == (mod.FAILED, 2.5)


def test_a_read_timeout_is_unknown_not_failed(daemon):
    mod, fake = daemon
    fake.answer = fake.ReadTimeout("read timed out")
    assert mod.post_to_discord(CFG, {}, ping_here=True) == (mod.UNKNOWN, None)


def test_a_connect_timeout_never_sent_anything_so_it_is_failed(daemon):
    mod, fake = daemon
    fake.answer = fake.ConnectTimeout("connect timed out")
    assert mod.post_to_discord(CFG, {}, ping_here=True) == (mod.FAILED, None)


@pytest.mark.parametrize("status", [502, 504])
def test_a_relay_5xx_that_may_have_posted_is_unknown(daemon, status):
    mod, fake = daemon
    fake.answer = Resp(status, {"error": "discord_timeout", "may_have_posted": True})
    assert mod.post_to_discord(CFG, {}, ping_here=False) == (mod.UNKNOWN, None)


def test_a_relay_500_is_a_plain_failure(daemon):
    mod, fake = daemon
    fake.answer = Resp(500, {"error": "relay_error"})
    assert mod.post_to_discord(CFG, {}, ping_here=False) == (mod.FAILED, None)


# --- process_core: what the sidecar says, and whether the next scan resends ---

def _arm(mod, monkeypatch, tmp_path, outcome):
    core = tmp_path / CORE_NAME
    core.write_bytes(b"\0" * 16)
    posts = []

    def post(cfg, embed, ping_here):
        posts.append(ping_here)
        return outcome

    monkeypatch.setattr(mod, "post_to_discord", post)
    monkeypatch.setattr(mod, "core_is_complete", lambda c: True)
    monkeypatch.setattr(mod, "resolve_port", lambda pid, cache: 27015)
    monkeypatch.setattr(mod, "find_binary_for_port", lambda port: "/bin/true")
    monkeypatch.setattr(mod, "run_gdb", lambda b, c: ("", ""))
    return core, posts


def _sidecar(core):
    return json.loads(core.with_suffix(core.suffix + ".reported").read_text(encoding="utf-8"))


def test_unknown_is_recorded_and_the_next_scan_does_not_resend(daemon, monkeypatch, tmp_path):
    mod, _ = daemon
    core, posts = _arm(mod, monkeypatch, tmp_path, (mod.UNKNOWN, None))
    deduper = mod.HerePingDeduper()
    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    state = _sidecar(core)
    assert state["delivery"] == "unknown"
    assert state["discord_posted"] is False
    assert state["post_attempts"] == 1

    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    assert len(posts) == 1


def test_a_failure_is_still_retried_on_the_next_scan(daemon, monkeypatch, tmp_path):
    mod, _ = daemon
    core, posts = _arm(mod, monkeypatch, tmp_path, (mod.FAILED, None))
    deduper = mod.HerePingDeduper()
    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    assert _sidecar(core)["delivery"] == "failed"
    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    assert len(posts) == 2
    assert _sidecar(core)["post_attempts"] == 2


def test_a_429_waits_out_retry_after_before_resending(daemon, monkeypatch, tmp_path):
    mod, _ = daemon
    core, posts = _arm(mod, monkeypatch, tmp_path, (mod.FAILED, 30.0))
    deduper = mod.HerePingDeduper()
    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    state = _sidecar(core)
    assert state["retry_not_before"] >= time.time() + 29

    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    assert len(posts) == 1, "resent before Retry-After elapsed"

    monkeypatch.setattr(mod.time, "time", lambda: state["retry_not_before"] + 1)
    mod.process_core(CFG, core, {}, deduper, "127.0.0.1")
    assert len(posts) == 2


def test_a_sidecar_from_before_this_change_is_still_retried(daemon, monkeypatch, tmp_path):
    mod, _ = daemon
    core, posts = _arm(mod, monkeypatch, tmp_path, (mod.POSTED, None))
    core.with_suffix(core.suffix + ".reported").write_text(
        json.dumps({"discord_posted": False, "post_attempts": 1}), encoding="utf-8")
    mod.process_core(CFG, core, {}, mod.HerePingDeduper(), "127.0.0.1")
    assert len(posts) == 1
    state = _sidecar(core)
    assert state["delivery"] == "posted" and state["discord_posted"] is True
