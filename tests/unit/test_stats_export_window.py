"""Offline tests for which matches scripts/ktp-stats-export.py selects, what it
keeps in sent.json, and how it hands MySQL the credential.

The window query runs for real, on SQLite with the few MySQL functions it uses
supplied. That shows which rows it picks; it is not a MySQL syntax check.
"""
import importlib.util
import json
import os
import re
import sqlite3
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ktp-stats-export.py"
NOW = datetime(2026, 11, 20, 12, 0, 0)


@pytest.fixture
def mod(tmp_path):
    spec = importlib.util.spec_from_file_location("_ktp_stats_export_w", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.STATE_PATH = str(tmp_path / "sent.json")
    return m


class _ArrayAgg:
    def __init__(self):
        self.rows = []

    def step(self, value):
        self.rows.append(json.loads(value))

    def finalize(self):
        return json.dumps(self.rows) if self.rows else None


def stamp(when):
    return None if when is None else when.strftime("%Y-%m-%d %H:%M:%S")


def epoch(text):
    if text is None:
        return None
    parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    return int(parsed.replace(tzinfo=timezone.utc).timestamp())


class SqliteDb:
    """`halves`: (match_id, half, match_type, start, end)."""

    def __init__(self, halves, now=NOW):
        self.now = now
        self.con = sqlite3.connect(":memory:")
        self.con.create_aggregate("json_arrayagg", 1, _ArrayAgg)
        self.con.create_function("unix_timestamp", 1, epoch)
        self.con.execute("create table ktp_matches (match_id, server_id, "
                         "map_name, half, match_type, start_time, end_time)")
        self.con.executemany(
            "insert into ktp_matches values (?, 1, 'dod_anzio', ?, ?, ?, ?)",
            [(m, h, t, stamp(s), stamp(e)) for m, h, t, s, e in halves])

    def json_rows(self, sql):
        def cutoff(found):
            return f"'{stamp(self.now - timedelta(hours=int(found[1])))}'"
        sql, n = re.subn(r"now\(\) - interval (\d+) hour", cutoff, sql)
        assert n <= 1
        return json.loads(self.con.execute(sql).fetchone()[0] or "[]")


def two_halves(first_end, *, types_=(0, 0), second_done=True):
    """Two 20-minute halves, half an hour apart end to end."""
    long = timedelta(minutes=20)
    second_end = first_end + timedelta(minutes=30)
    return [("m1", 1, types_[0], first_end - long, first_end),
            ("m1", 2, types_[1], second_end - long,
             second_end if second_done else None)]


def test_a_match_leaving_the_window_still_carries_both_halves(mod):
    """The first half ended before the cutoff and the second after it."""
    first_end = NOW - timedelta(hours=48, minutes=15)
    halves = two_halves(first_end)
    [row] = mod.fetch_matches(SqliteDb(halves), 48, None)
    assert row["halfCount"] == 2
    assert row["startedAt"] == epoch(stamp(halves[0][3]))
    assert row["endedAt"] == epoch(stamp(halves[1][4]))


def test_a_match_reads_the_same_on_every_tick_until_it_is_gone(mod):
    """A row that changes as it ages out is a new payload, and is sent again."""
    end = NOW + timedelta(minutes=30)
    seen = []
    for minutes in range(0, 49 * 60, 10):
        tick = end + timedelta(minutes=minutes)
        rows = mod.fetch_matches(SqliteDb(two_halves(NOW), tick), 48, None)
        seen.append(rows)
    present = [r for r in seen if r]
    assert all(r == seen[0] for r in present)
    assert len(present) == 48 * 6 + 1, "gone 48 h after the last half ended"
    assert seen[-1] == []


def test_a_match_at_half_time_is_sent_as_before(mod):
    """Entering the window: one finished half counts, the running one does not."""
    halves = two_halves(NOW - timedelta(minutes=5), second_done=False)
    [row] = mod.fetch_matches(SqliteDb(halves), 48, None)
    assert row["halfCount"] == 1
    assert row["startedAt"] == epoch(stamp(halves[0][3]))
    assert row["endedAt"] == epoch(stamp(halves[0][4]))


def test_half_time_then_final_then_silence_until_the_match_is_gone(mod, monkeypatch):
    """Every tick from half time until after the match leaves the window."""
    done = two_halves(NOW)
    running = two_halves(NOW, second_done=False)
    match_end = done[1][4]
    clock = {}
    posts = []

    def answer(url, secret, payload, quiet):
        posts.extend((clock["now"], m) for m in payload["matches"])
        return mod.PostResult(True, json.dumps({"matches": [
            {**m, "result": "staged"} for m in payload["matches"]]}))

    monkeypatch.setattr(mod, "load_config", lambda: {
        "STATS_INGEST_URL": "http://site", "STATS_INGEST_SECRET": "s"})
    monkeypatch.setattr(mod, "Db", lambda *a, **k: SqliteDb(
        done if clock["now"] >= match_end else running, clock["now"]))
    monkeypatch.setattr(mod, "build_match", lambda db, m, quiet: {
        **m, "statsComplete": m["halfCount"] == 2})
    monkeypatch.setattr(mod, "post", answer)
    monkeypatch.setattr(sys, "argv", ["x", "--quiet"])

    for minutes in range(0, 50 * 60, 10):
        clock["now"] = NOW + timedelta(minutes=minutes)
        assert mod.main() == 0

    first_start = epoch(stamp(done[0][3]))
    assert [(when, m["halfCount"], m["startedAt"]) for when, m in posts] == [
        (NOW, 1, first_start), (match_end, 2, first_start)]

    # The site may still be owed the match on its last tick in the window.
    clock["now"] = match_end + timedelta(hours=48)
    mod.save_sent({})
    assert mod.main() == 0
    assert posts[-1][0] == clock["now"]
    assert (posts[-1][1]["halfCount"], posts[-1][1]["startedAt"]) == (2, first_start)


def test_the_types_still_gate_the_match_and_a_mixed_one_says_so(mod):
    recent = NOW - timedelta(hours=1)
    scrim = two_halves(recent, types_=(1, 1))
    assert mod.fetch_matches(SqliteDb(scrim), 48, None) == []
    mixed = two_halves(recent, types_=(1, 0))
    [row] = mod.fetch_matches(SqliteDb(mixed), 48, None)
    assert (row["halfCount"], row["matchType"]) == (2, 1)


def _tick(mod, monkeypatch, ids, *argv):
    monkeypatch.setattr(mod, "load_config", lambda: {
        "STATS_INGEST_URL": "http://site", "STATS_INGEST_SECRET": "s"})
    monkeypatch.setattr(mod, "Db", lambda *a, **k: object())
    monkeypatch.setattr(mod, "fetch_matches",
                        lambda *a: [{"gameMatchId": i} for i in ids])
    monkeypatch.setattr(mod, "build_match", lambda db, m, quiet: {
        **m, "statsComplete": True})
    monkeypatch.setattr(mod, "post", lambda url, secret, payload, quiet:
                        mod.PostResult(True, json.dumps({"matches": [
                            {**m, "result": "staged"}
                            for m in payload["matches"]]})))
    monkeypatch.setattr(sys, "argv", ["x", "--quiet", *argv])
    assert mod.main() == 0
    return set(mod.load_sent())


def test_sent_state_forgets_a_match_that_left_the_window(mod, monkeypatch):
    assert _tick(mod, monkeypatch, ["a", "b"]) == {"a", "b"}
    assert _tick(mod, monkeypatch, ["b", "c"]) == {"b", "c"}


def test_a_narrower_hand_run_forgets_nothing(mod, monkeypatch):
    assert _tick(mod, monkeypatch, ["a", "b"]) == {"a", "b"}
    assert _tick(mod, monkeypatch, ["c"], "--hours", "1") == {"a", "b", "c"}


def _capture(mod, monkeypatch, password):
    seen = {}

    def run(argv, **kw):
        seen["argv"] = argv
        for arg in argv:
            if arg.startswith("--defaults-file="):
                seen["path"] = arg.partition("=")[2]
                seen["mode"] = os.stat(seen["path"]).st_mode & 0o777
                # A second open of a live temp file is refused on Windows.
                if os.name == "posix":
                    seen["text"] = Path(seen["path"]).read_text()
        return types.SimpleNamespace(returncode=0, stdout="NULL", stderr="")

    monkeypatch.setattr(mod.subprocess, "run", run)
    assert mod.Db("reader", password).json_rows("select 1") == []
    return seen


def test_the_credential_goes_through_an_option_file(mod, monkeypatch):
    seen = _capture(mod, monkeypatch, "p#w")
    assert not any("p#w" in a for a in seen["argv"])
    assert seen["argv"][1].startswith("--defaults-file="), "mysql needs it first"
    assert not os.path.exists(seen["path"])
    if os.name == "posix":
        assert seen["mode"] == 0o600
        assert seen["text"] == '[client]\npassword="p#w"\n'


def test_no_password_leaves_the_client_defaults_alone(mod, monkeypatch):
    assert "path" not in _capture(mod, monkeypatch, "")


def test_an_option_file_escapes_what_mysql_would_read(mod):
    assert mod.option_file('a"b\\c') == '[client]\npassword="a\\"b\\\\c"\n'
