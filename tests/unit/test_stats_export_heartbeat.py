"""Offline tests for the idle heartbeat in scripts/ktp-stats-export.py.

The site's stats-ingest health alert goes amber, then red, by the age of the
last CLEAN run it recorded. An exporter that exits 0 without posting when the
league is quiet leaves that age growing, so a healthy idle exporter pages. A
timer run with nothing to send therefore POSTs an empty `matches` list, and a
failed heartbeat must fail the unit exactly as a failed match post does.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ktp-stats-export.py"


@pytest.fixture()
def mod(tmp_path, monkeypatch):
    monkeypatch.setenv("STATS_EXPORT_STATE", str(tmp_path / "sent.json"))
    spec = importlib.util.spec_from_file_location("_ktp_stats_export_hb", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.STATE_PATH = str(tmp_path / "sent.json")
    return m


def _wire(mod, monkeypatch, *, matches, post_ok=True):
    posts = []
    monkeypatch.setattr(mod, "load_config", lambda: {
        "STATS_INGEST_URL": "http://site/api/internal/stats-ingest",
        "STATS_INGEST_SECRET": "s"})
    monkeypatch.setattr(mod, "Db", lambda *a, **k: object())
    monkeypatch.setattr(mod, "fetch_matches", lambda db, h, mid: list(matches))
    monkeypatch.setattr(mod, "build_match",
                        lambda db, m, quiet: {"gameMatchId": m["gameMatchId"],
                                              "statsComplete": True})

    def post(url, secret, payload, quiet):
        posts.append((url, secret, payload))
        return mod.PostResult(post_ok, json.dumps({"matches": [
            {"gameMatchId": m["gameMatchId"], "result": "staged"}
            for m in payload["matches"]]}) if post_ok else "")

    monkeypatch.setattr(mod, "post", post)
    return posts


def _run(mod, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["ktp-stats-export.py", "--quiet", *argv])
    return mod.main()


class TestIdleHeartbeat:
    def test_an_empty_window_posts_an_empty_run(self, mod, monkeypatch):
        posts = _wire(mod, monkeypatch, matches=[])
        assert _run(mod, monkeypatch) == 0
        assert len(posts) == 1
        url, secret, payload = posts[0]
        assert url.endswith("/stats-ingest") and secret == "s"
        assert payload["matches"] == []
        assert payload["source"] == "hlstatsx"
        assert "rederive" not in payload

    def test_a_window_already_sent_unchanged_also_heartbeats(
            self, mod, monkeypatch):
        """The common idle shape: a match sits in the 48 h window, already
        sent, so nothing is fresh. Without a heartbeat here the health card
        still ages for two days after every match."""
        posts = _wire(mod, monkeypatch, matches=[{"gameMatchId": "m1"}])
        assert _run(mod, monkeypatch) == 0
        assert [len(p[2]["matches"]) for p in posts] == [1]
        assert _run(mod, monkeypatch) == 0
        assert [len(p[2]["matches"]) for p in posts] == [1, 0]

    def test_a_failed_heartbeat_fails_the_unit(self, mod, monkeypatch):
        posts = _wire(mod, monkeypatch, matches=[], post_ok=False)
        assert _run(mod, monkeypatch) == 1
        assert len(posts) == 1

    def test_a_failed_match_post_still_fails_the_unit(self, mod, monkeypatch):
        """Control for the above: the existing failure path is unchanged."""
        _wire(mod, monkeypatch, matches=[{"gameMatchId": "m1"}], post_ok=False)
        assert _run(mod, monkeypatch) == 1


class TestNoHeartbeat:
    def test_a_dry_run_posts_nothing(self, mod, monkeypatch):
        posts = _wire(mod, monkeypatch, matches=[])
        assert _run(mod, monkeypatch, "--dry-run") == 0
        assert posts == []

    def test_a_targeted_run_that_finds_nothing_posts_nothing(
            self, mod, monkeypatch):
        posts = _wire(mod, monkeypatch, matches=[])
        assert _run(mod, monkeypatch, "--match-id", "nope") == 0
        assert posts == []

    def test_a_run_with_matches_sends_no_extra_heartbeat(self, mod, monkeypatch):
        posts = _wire(mod, monkeypatch, matches=[{"gameMatchId": "m1"}])
        assert _run(mod, monkeypatch) == 0
        assert [len(p[2]["matches"]) for p in posts] == [1]
