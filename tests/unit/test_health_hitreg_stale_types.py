"""ktp-data-server-health.sh: the hit-registration stale leg counts every type with shot detail on.

It counted 12-man halves only, while the fleet runs shot detail on four match types,
so a week of league matches and scrims with a dead emitter said nothing.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ktp-data-server-health.sh"
CFG = ROOT / "config" / "online" / "dodserver.cfg.example"


def test_the_stale_count_is_keyed_on_the_shot_detail_bitmask():
    text = SCRIPT.read_text(encoding="utf-8")
    stale = text.split("if stale=$(mysql", 1)[1].split("2>/dev/null); then", 1)[0]
    assert "match_type = 2" not in stale
    assert "((${HITREG_SHOT_DETAIL_TYPES} >> match_type) & 1) = 1" in stale


def test_the_default_mask_matches_the_shipped_server_config():
    text = SCRIPT.read_text(encoding="utf-8")
    default = re.search(r'^HITREG_SHOT_DETAIL_TYPES="\$\{HITREG_SHOT_DETAIL_TYPES:-(\d+)\}"',
                        text, re.M).group(1)
    cfg = re.search(r'^\s*ktp_shot_detail_types\s+"?(\d+)', CFG.read_text(encoding="utf-8"),
                    re.M).group(1)
    assert default == cfg


def test_a_non_numeric_mask_never_reaches_the_query():
    text = SCRIPT.read_text(encoding="utf-8")
    guard = text.index('case "$HITREG_SHOT_DETAIL_TYPES" in')
    assert guard < text.index("if stale=$(mysql")
