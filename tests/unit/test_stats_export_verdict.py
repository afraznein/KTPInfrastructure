"""Offline tests for how scripts/ktp-stats-export.py reads the site's reply.

A 200 is not proof that a match was stored: the site stages each match on its
own and reports each one. The exporter used to mark a whole chunk as sent on any
2xx, and a match marked as sent is never posted again until its content changes.

The replies come through a stubbed `urlopen`, so `post`, the parsing and the
state files are all the shipped code. Each site shape is covered: one that
answers 200 with a rejection, and one that answers 500 and says `retryable`.
"""
import importlib.util
import io
import json
import sys
import types
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ktp-stats-export.py"


class Site:
    """Stores what it is sent, unless told to refuse. `new` picks the shape."""

    def __init__(self, new):
        self.new = new
        self.posts = []
        self.stored = {}
        self.down = set()        # ids the database fails on
        self.bad = set()         # ids refused for their content
        self.correlation_error = None
        self.raw = None          # (status, body) sent instead of a report

    def urlopen(self, req, timeout=None):
        matches = json.loads(req.data)["matches"]
        self.posts.append([m["gameMatchId"] for m in matches])
        if self.raw is not None:
            return self._answer(*self.raw)
        if not matches:
            return self._answer(200, json.dumps({"heartbeat": True}))
        results = [self._stage(m) for m in matches]
        lost = any(m["gameMatchId"] in self.down for m in matches)
        body = {"correlationError": self.correlation_error, "matches": results}
        failed = self.correlation_error or (self.new and lost)
        return self._answer(500 if failed else 200, json.dumps(body))

    def _stage(self, m):
        mid = m["gameMatchId"]
        if mid in self.down or mid in self.bad:
            out = {"gameMatchId": mid, "result": "rejected", "reason": "no"}
            if self.new:
                out["retryable"] = mid in self.down
            return out
        same = self.stored.get(mid) == m
        self.stored[mid] = m
        return {"gameMatchId": mid, "result": "unchanged" if same else "staged"}

    @staticmethod
    def _answer(status, body):
        raw = io.BytesIO(body.encode())
        if status >= 400:
            raise urllib.error.HTTPError("http://site", status, "err", {}, raw)
        raw.status = status
        return raw


class Rig:
    def __init__(self, mod, site, monkeypatch):
        self.mod, self.site, self.clock = mod, site, 1_000_000.0
        self.matches = {"m1": 1, "m2": 1}
        monkeypatch.setattr(mod, "load_config", lambda: {
            "STATS_INGEST_URL": "http://site", "STATS_INGEST_SECRET": "s"})
        monkeypatch.setattr(mod, "Db", lambda *a, **k: object())
        monkeypatch.setattr(mod, "fetch_matches", lambda db, h, mid: [
            {"gameMatchId": k} for k in self.matches])
        monkeypatch.setattr(mod, "build_match", lambda db, m, quiet: {
            "gameMatchId": m["gameMatchId"], "statsComplete": True,
            "v": self.matches[m["gameMatchId"]]})
        monkeypatch.setattr(mod.urllib.request, "urlopen", site.urlopen)
        monkeypatch.setattr(mod, "time", types.SimpleNamespace(
            time=lambda: self.clock), raising=False)
        self._mp = monkeypatch

    def tick(self, *argv, minutes=10):
        self._mp.setattr(sys, "argv", ["x", "--quiet", *argv])
        code = self.mod.main()
        self.clock += minutes * 60
        return code

    def sent(self):
        return set(self.mod.load_sent())


@pytest.fixture(params=[False, True], ids=["old-site", "new-site"])
def rig(request, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("_ktp_stats_export_v", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_PATH = str(tmp_path / "sent.json")
    return Rig(mod, Site(request.param), monkeypatch)


def test_a_clean_run_marks_everything_and_then_heartbeats(rig):
    assert rig.tick() == 0
    assert rig.sent() == {"m1", "m2"}
    assert rig.tick() == 0
    assert rig.site.posts == [["m1", "m2"], []]


def test_a_match_the_site_could_not_store_is_sent_again_alone(rig):
    rig.site.down = {"m1"}
    assert rig.tick() == 1
    assert rig.sent() == {"m2"}, "only what the site stored is sent"
    rig.site.down = set()
    assert rig.tick() == 0
    assert rig.site.posts == [["m1", "m2"], ["m1"]]
    assert rig.sent() == {"m1", "m2"}
    assert set(rig.site.stored) == {"m1", "m2"}


def test_a_match_that_stays_refused_is_retried_less_and_less(rig):
    rig.site.down = {"m1"}
    codes = [rig.tick() for _ in range(6 * 48)]  # the whole 48 h window
    tries = sum("m1" in p for p in rig.site.posts)
    assert 5 <= tries <= 12, tries
    assert codes.count(1) == tries, "each try that fails still fails the unit"
    assert len(rig.site.posts) == len(codes), "a waiting tick still heartbeats"
    rig.site.down = set()
    rig.clock += rig.mod.RETRY_CAP_SECONDS
    assert rig.tick() == 0
    assert rig.sent() == {"m1", "m2"}


def test_a_content_refusal_never_blocks_the_rest(rig):
    rig.site.bad = {"m1"}
    assert rig.tick() == 1
    assert rig.sent() == {"m2"}
    codes = [rig.tick() for _ in range(6 * 48)]
    if rig.site.new:
        assert codes.count(1) == 0, "said once per payload, then quiet"
        assert sum("m1" in p for p in rig.site.posts) <= 3


def test_a_changed_payload_is_sent_at_once_however_long_the_wait(rig):
    rig.site.bad = {"m1"}
    for _ in range(12):
        rig.tick()
    before = len([p for p in rig.site.posts if "m1" in p])
    rig.matches["m1"], rig.site.bad = 2, set()
    assert rig.tick() == 0
    assert len([p for p in rig.site.posts if "m1" in p]) == before + 1
    assert rig.sent() == {"m1", "m2"}


def test_a_refused_correction_that_is_reverted_is_still_sent(rig):
    """The refused stage may have cleared the site's copy, so the version sent
    earlier is no longer there to skip."""
    rig.tick()
    rig.matches["m1"], rig.site.down = 2, {"m1"}
    assert rig.tick() == 1
    rig.matches["m1"], rig.site.down = 1, set()
    assert rig.tick() == 0
    assert rig.site.posts[-1] == ["m1"]


@pytest.mark.parametrize("body", [
    "", "<html>login</html>", "[]", "null", "{}", '{"matches": 3}',
    '{"matches": [null, {"gameMatchId": ["m1"], "result": "staged"}]}',
    '{"matches": [{"gameMatchId": "m1", "res'])
@pytest.mark.parametrize("status", [200, 500])
def test_a_reply_that_says_nothing_marks_nothing(rig, status, body):
    rig.site.raw = (status, body)
    assert rig.tick() == 1
    assert rig.sent() == set()
    assert rig.mod.load_refused(rig.clock) == {}, "no answer is not a refusal"
    rig.site.raw = None
    assert rig.tick() == 0
    assert rig.sent() == {"m1", "m2"}


def test_a_match_missing_from_the_reply_is_sent_again(rig):
    rig.site.raw = (200, json.dumps(
        {"matches": [{"gameMatchId": "m1", "result": "staged"},
                     {"gameMatchId": "other", "result": "staged"}]}))
    assert rig.tick() == 1
    assert rig.sent() == {"m1"}


def test_a_failed_later_step_keeps_the_whole_chunk_unsent(rig):
    rig.site.correlation_error = "derive failed"
    assert rig.tick() == 1
    assert rig.sent() == set()
    rig.site.correlation_error = None
    assert rig.tick() == 0
    assert rig.site.posts == [["m1", "m2"], ["m1", "m2"]]


def test_a_dropped_connection_fails_the_run_and_marks_nothing(rig, monkeypatch):
    def reset(req, timeout=None):
        raise ConnectionResetError("reset")
    monkeypatch.setattr(rig.mod.urllib.request, "urlopen", reset)
    assert rig.tick() == 1
    assert rig.sent() == set()


def test_resend_and_match_id_ignore_the_wait(rig):
    rig.site.bad = {"m1"}
    for _ in range(12):
        rig.tick()
    count = len(rig.site.posts)
    assert rig.tick("--resend") == 1
    assert rig.site.posts[count] == ["m1", "m2"]


def test_a_damaged_refusal_file_only_costs_an_early_retry(rig):
    path = Path(rig.mod.refused_path())
    path.write_text(json.dumps({"m1": "x", "m2": {"digest": 1}}))
    assert rig.tick() == 0
    path.write_text("{not json")
    assert rig.tick() == 0
