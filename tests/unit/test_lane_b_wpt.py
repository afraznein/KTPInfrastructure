"""The new_bot `.wpt` codec and the dod_thunder2.wpt it produces.

Everything here runs without third-party files except the stock round-trip, which needs
new_bot's own `.wpt` files and skips without them: point KTP_NEWBOT_WAYPOINTS at a directory
holding them (taken from the pinned new_bot 0.2.2 archive). They are not ours to commit.
"""

from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path

import pytest

from scripts import lane_b_waypoints as wp

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "build/lane-b/Dockerfile"
STOCK_DIR = Path(os.environ.get("KTP_NEWBOT_WAYPOINTS", "C:/ktp-newbot-dl/data"))


def _graph() -> dict:
    return json.loads(wp.GRAPH.read_text(encoding="utf-8"))


def test_committed_wpt_is_exactly_what_encode_produces():
    assert wp.WPT.read_bytes() == wp.encode_graph(_graph())


def test_encode_is_deterministic():
    assert wp.encode_graph(_graph()) == wp.encode_graph(_graph())


def test_decoded_wpt_has_the_graphs_geometry():
    graph = _graph()
    back = wp.graph_from_wpt(wp.decode_wpt(wp.WPT.read_bytes()))
    assert back["map"] == graph["map"]
    assert back["origins"] == [n["origin"] for n in graph["nodes"]]
    assert back["edges"] == sorted(sorted(e) for e in graph["edges"])


def test_header_fields():
    data = wp.WPT.read_bytes()
    assert data[:8] == b"new_bot\0"
    version, header_word, count = struct.unpack_from("<iii", data, 8)
    assert (version, header_word, count) == (3, 0, len(_graph()["nodes"]))
    assert data[0x14:0x34].rstrip(b"\0") == b"dod_thunder2"
    assert data[0x34:0x74].rstrip(b"\0") == wp.WPT_CREATOR.encode()
    paths = 2 * len(_graph()["nodes"]) + 2 * 2 * len(_graph()["edges"])
    assert len(data) == 0x74 + 32 * count + paths + wp.FLAG_PRIORITY_SLOTS


def test_every_node_is_a_plain_neutral_path_node():
    wpt = wp.decode_wpt(wp.WPT.read_bytes())
    for n in wpt.nodes:
        assert (n.flags, n.connect, n.reserved, n.aim) == (0, wp.WPT_NO_CONNECT, 0, (0.0, 0.0, 0.0))
    assert wpt.flag_priorities == bytes([1]) * wp.FLAG_PRIORITY_SLOTS


def test_paths_run_both_ways():
    wpt = wp.decode_wpt(wp.WPT.read_bytes())
    for a, targets in enumerate(wpt.paths):
        assert targets == sorted(targets)
        for b in targets:
            assert a in wpt.paths[b]


def test_a_one_way_path_is_refused_on_the_way_back():
    wpt = wp.decode_wpt(wp.WPT.read_bytes())
    wpt.paths[0] = wpt.paths[0] + [len(wpt.nodes) - 1]
    with pytest.raises(ValueError, match="one-way"):
        wp.graph_from_wpt(wp.decode_wpt(wp.encode_wpt(wpt)))


def test_flags_connect_aim_and_slack_survive_a_round_trip():
    wpt = wp.Wpt("m", [wp.WptNode((1.5, -2.0, 36.0), wp.WPT_AXIS | 1 << 19, 4, 0,
                                  (-41.0, 30.5, 0.0)), wp.WptNode((0.0, 0.0, 0.0), wp.WPT_DELETED)],
                 [[1], []], "me", creator_slack=b"older", header_word=3,
                 flag_priorities=bytes(range(1, 25)))
    data = wp.encode_wpt(wpt)
    assert wp.decode_wpt(data) == wpt
    assert wp.encode_wpt(wp.decode_wpt(data)) == data


def test_version_2_has_no_flag_priorities():
    wpt = wp.Wpt("m", [wp.WptNode((0.0, 0.0, 36.0))], [[]], version=2, flag_priorities=b"")
    data = wp.encode_wpt(wpt)
    assert len(data) == 0x74 + 32 + 2
    assert wp.decode_wpt(data) == wpt


@pytest.mark.parametrize("mangle, message", [
    (lambda d: b"old_bot\0" + d[8:], "magic"),
    (lambda d: d[:8] + struct.pack("<i", 9) + d[12:], "version"),
    (lambda d: d[:-1], "bytes after the path lists"),
    (lambda d: d + b"\1", "bytes after the path lists"),
    (lambda d: d[:0x74 + 10], "truncated"),
    (lambda d: d[:0x14] + b"x" * 32 + d[0x34:], "unterminated"),
])
def test_malformed_files_are_refused(mangle, message):
    with pytest.raises(ValueError, match=message):
        wp.decode_wpt(mangle(wp.WPT.read_bytes()))


def test_a_path_to_a_missing_node_is_refused():
    wpt = wp.decode_wpt(wp.WPT.read_bytes())
    wpt.paths[0] = [len(wpt.nodes)]
    with pytest.raises(ValueError, match="does not exist"):
        wp.encode_wpt(wpt)


def test_an_overlong_map_name_is_refused():
    with pytest.raises(ValueError, match="does not fit"):
        wp.encode_wpt(wp.Wpt("m" * 32, [], []))


def test_validate_catches_a_stale_wpt(tmp_path):
    stale = tmp_path / "stale.wpt"
    stale.write_bytes(wp.WPT.read_bytes()[:-1] + b"\2")
    assert wp.main(["validate", "--wpt", str(stale)]) == 1
    assert wp.main(["validate"]) == 0


def test_the_image_installs_it_where_new_bot_looks_after_the_unzip():
    text = DOCKERFILE.read_text(encoding="utf-8")
    dest = "/opt/hlds/dod/new_bot/waypoints/dod_thunder2.wpt"
    copy = re.search(rf"^COPY waypoints/dod_thunder2\.wpt {re.escape(dest)}$", text, re.M)
    unzip = text.find("unzip -q -o /tmp/new_bot.zip -d /opt/hlds")
    assert copy and 0 <= unzip < copy.start()


def _stock_files() -> list[Path]:
    return sorted(STOCK_DIR.glob("*.wpt")) if STOCK_DIR.is_dir() else []


@pytest.mark.parametrize("path", _stock_files() or [None], ids=lambda p: p.name if p else "absent")
def test_stock_files_round_trip_byte_identical(path):
    if path is None:
        pytest.skip(f"no new_bot .wpt files at {STOCK_DIR}; set KTP_NEWBOT_WAYPOINTS")
    data = path.read_bytes()
    wpt = wp.decode_wpt(data)
    assert wpt.map == path.stem
    assert wp.encode_wpt(wpt) == data
