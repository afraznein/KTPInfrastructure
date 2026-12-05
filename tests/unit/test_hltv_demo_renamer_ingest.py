"""hltv-demo-renamer: which log lines it trusts, and the read across midnight.

A line counts only if it is the plugin's own log line, anchored at the start, and
every field that ends up in a filename is plain. The midnight test drives the real
read path against an in-memory SFTP stand-in and a fixed clock; no SSH.
"""
from __future__ import annotations

import importlib.util
import io
import sys
import types
from datetime import datetime as real_datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "hltv-demo-renamer.py"

OPEN = ("L 09/09/2026 - 20:54:06: [KTPHLTVRecorder.amxx] [KTP HLTV] MATCH_WINDOW_OPEN "
        "match_id=1.3-6704-NY1 half=h1 match_type=12man map=dod_harrington "
        "hltv_port=27035 wall_time=1789000000 enabled=1")
CLOSE = ("L 09/09/2026 - 23:59:58: [KTPHLTVRecorder.amxx] [KTP HLTV] MATCH_WINDOW_CLOSE "
         "match_id=1.3-6704-NY1 match_type=12man map=dod_harrington "
         "hltv_port=27035 wall_time=1789010000 score=1-0")


@pytest.fixture
def mod(monkeypatch):
    try:
        import paramiko  # noqa: F401
    except ImportError:
        monkeypatch.setitem(sys.modules, "paramiko", types.ModuleType("paramiko"))
    spec = importlib.util.spec_from_file_location("hltv_demo_renamer_ingest", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# -- which lines count --

def test_the_plugins_own_lines_parse(mod):
    assert mod.parse_window_line(OPEN)[0] == "open"
    kind, kv = mod.parse_window_line(CLOSE)
    assert kind == "close" and kv["match_id"] == "1.3-6704-NY1"


def test_a_trailing_carriage_return_still_parses(mod):
    assert mod.parse_window_line(OPEN + "\r")[0] == "open"


@pytest.mark.parametrize("line", [
    # Another plugin's line carrying the marker, e.g. relayed chat.
    "L 09/09/2026 - 21:00:00: [chat.amxx] say [KTP HLTV] MATCH_WINDOW_CLOSE "
    "match_id=1.3-6704-NY1 match_type=12man map=x hltv_port=27035 wall_time=1",
    # The marker with no log prefix at all.
    "[KTP HLTV] MATCH_WINDOW_CLOSE match_id=1.3-6704-NY1 hltv_port=27035 wall_time=1",
    # The plugin prefix, but not at the start of the line.
    "junk " + CLOSE,
])
def test_a_forged_line_is_ignored(mod, line):
    assert mod.parse_window_line(line) is None


@pytest.mark.parametrize("field,value", [
    ("match_id", "../../etc/x"),
    ("map", "dod_x/../../y"),
    ("match_type", "ktp/x"),
    ("half", "h1;rm"),
])
def test_a_field_that_could_leave_the_directory_is_refused(mod, field, value):
    line = OPEN.replace(
        {"match_id": "match_id=1.3-6704-NY1", "map": "map=dod_harrington",
         "match_type": "match_type=12man", "half": "half=h1"}[field],
        f"{field}={value}")
    assert value in line
    assert mod.parse_window_line(line) is None


# -- the read across midnight --

class FakeSFTP:
    def __init__(self, files):
        self.files = files

    def stat(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return types.SimpleNamespace(st_size=len(self.files[path]))

    def open(self, path, mode="r"):
        return io.BytesIO(self.files[path])


def _clock(monkeypatch, mod, when):
    class Fixed(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return when
    monkeypatch.setattr(mod, "datetime", Fixed)


def _tailer(mod, files):
    t = mod.HostTailer("NY", "192.0.2.1", "dodserver", [27015])
    t._connect = lambda: None
    t._sftp = FakeSFTP(files)
    return t


def _path(day):
    return f"/home/dodserver/dod-27015/serverfiles/dod/addons/ktpamx/logs/L{day}.log"


def test_lines_written_to_yesterdays_log_after_the_last_poll_are_read(mod, monkeypatch):
    files = {_path("20260909"): (OPEN + "\n").encode()}
    state = mod.State()
    t = _tailer(mod, files)

    _clock(monkeypatch, mod, real_datetime(2026, 9, 9, 23, 59, 40))
    assert t.read_new_lines(state) == [OPEN]

    # The CLOSE lands after that poll and before midnight.
    files[_path("20260909")] += (CLOSE + "\n").encode()
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 0, 0, 10))
    assert t.read_new_lines(state) == [CLOSE]
    assert "NY/27015/20260909" not in state.log_offsets, "a drained day is let go"


def test_a_torn_last_line_keeps_yesterdays_offset_for_the_next_poll(mod, monkeypatch):
    files = {_path("20260909"): (OPEN + "\n").encode()}
    state = mod.State()
    t = _tailer(mod, files)
    _clock(monkeypatch, mod, real_datetime(2026, 9, 9, 23, 59, 40))
    t.read_new_lines(state)

    files[_path("20260909")] += CLOSE[:40].encode()
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 0, 0, 10))
    assert t.read_new_lines(state) == []
    assert "NY/27015/20260909" in state.log_offsets

    files[_path("20260909")] += (CLOSE[40:] + "\n").encode()
    assert t.read_new_lines(state) == [CLOSE]
    assert "NY/27015/20260909" not in state.log_offsets


def test_offsets_older_than_yesterday_are_pruned(mod, monkeypatch):
    state = mod.State()
    state.log_offsets = {"NY/27015/20260901": 5, "ATL/27015/20260901": 5}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 9, 0, 0))
    _tailer(mod, {}).read_new_lines(state)
    assert "NY/27015/20260901" not in state.log_offsets
    assert "ATL/27015/20260901" in state.log_offsets, "only this tailer's region"
    assert "NY" in state.last_read_ok


OPEN2 = OPEN.replace("1.3-6704-NY1", "1.3-6705-NY1")
CLOSE2 = CLOSE.replace("1.3-6704-NY1", "1.3-6705-NY1")


class FailingSFTP(FakeSFTP):
    def __init__(self, files, fail_path):
        super().__init__(files)
        self.fail_path = fail_path

    def stat(self, path):
        if path == self.fail_path:
            raise EOFError("torn transport")
        return super().stat(path)


def _outage_files():
    # Read up to OPEN on 09-08, then down until 09-10 09:00.
    return {_path("20260908"): (OPEN + "\n" + CLOSE + "\n").encode(),
            _path("20260909"): (OPEN2 + "\n" + CLOSE2 + "\n").encode()}


def test_an_outage_of_two_days_reads_every_missed_day(mod, monkeypatch):
    files = _outage_files()
    state = mod.State()
    state.log_offsets = {"NY/27015/20260908": len(OPEN) + 1}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 9, 0, 0))
    assert _tailer(mod, files).read_new_lines(state) == [CLOSE, OPEN2, CLOSE2]
    assert not [k for k in state.log_offsets if k < "NY/27015/20260910"]
    assert state.oldest_unread_log() is None


def test_a_failed_read_mid_catch_up_holds_the_day(mod, monkeypatch):
    files = _outage_files()
    state = mod.State()
    state.log_offsets = {"NY/27015/20260908": len(OPEN) + 1}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 9, 0, 0))
    t = _tailer(mod, files)
    t._sftp = FailingSFTP(files, _path("20260909"))
    t._disconnect = lambda: None
    assert t.read_new_lines(state) == [CLOSE]
    assert "NY" not in state.last_read_ok
    assert state.oldest_unread_log() == "20260909", "the sweep must hold"

    t._sftp = FakeSFTP(files)
    assert t.read_new_lines(state) == [OPEN2, CLOSE2]
    assert state.oldest_unread_log() is None


def test_a_finished_day_with_a_torn_last_line_still_drains(mod, monkeypatch):
    files = {_path("20260908"): (OPEN + "\n" + CLOSE).encode()}
    state = mod.State()
    state.log_offsets = {"NY/27015/20260908": 0}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 9, 0, 0))
    assert _tailer(mod, files).read_new_lines(state) == [OPEN, CLOSE]
    assert state.oldest_unread_log() is None


def test_offsets_past_the_catch_up_floor_or_for_a_dropped_port_are_let_go(mod, monkeypatch):
    state = mod.State()
    state.log_offsets = {"NY/27015/20250101": 5, "NY/27099/20260909": 5}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 9, 0, 0))
    _tailer(mod, {}).read_new_lines(state)
    assert state.oldest_unread_log() is None
    assert set(state.log_offsets) == {"NY/27015/20260910"}


def test_the_saved_state_carries_the_oldest_unread_day(mod, tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(mod, "STATE_DIR", tmp_path)
    monkeypatch.setattr(mod, "STATE_FILE", tmp_path / "state.json")
    _clock(monkeypatch, mod, real_datetime(2026, 9, 10, 9, 0, 0))
    state = mod.State()
    state.log_offsets = {"NY/27015/20260908": 3, "NY/27015/20260909": 3}
    state.save()
    assert json.loads((tmp_path / "state.json").read_text())["oldest_unread_log"] == "20260908"


def test_the_saved_state_names_every_region_the_renamer_tails(mod, tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(mod, "STATE_DIR", tmp_path)
    monkeypatch.setattr(mod, "STATE_FILE", tmp_path / "state.json")
    mod.State().save()
    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved["expected_regions"] == sorted(mod.GAME_HOSTS)


# -- a separator inside a logged line is not a line break --

@pytest.mark.parametrize("sep", [" ", "\u0085", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\r"])
def test_player_text_cannot_start_a_line_of_its_own(mod, monkeypatch, sep):
    chat = 'L 09/09/2026 - 21:00:00: [chat.amxx] say "gg' + sep + CLOSE + '"'
    files = {_path("20260909"): (OPEN + "\n" + chat + "\n").encode()}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 9, 23, 59, 40))
    lines = _tailer(mod, files).read_new_lines(mod.State())
    parsed = [mod.parse_window_line(ln) for ln in lines]
    assert [p[0] for p in parsed if p] == ["open"]


def test_control_crlf_lines_still_parse_through_the_read(mod, monkeypatch):
    files = {_path("20260909"): (OPEN + "\r\n" + CLOSE + "\r\n").encode()}
    _clock(monkeypatch, mod, real_datetime(2026, 9, 9, 23, 59, 40))
    lines = _tailer(mod, files).read_new_lines(mod.State())
    assert [mod.parse_window_line(ln)[0] for ln in lines] == ["open", "close"]
