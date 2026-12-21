"""Guards for `scripts/amxx_version.py`'s anchored version read.

Each case builds its own XXMA container, so nothing here needs a compiler or
the fleet. The `+` cases are the measured one: the runner's test-mode
KTPPracticeMode and KTPAdminAudit declare `1.4.14+test` / `2.11.1+test`, the
decoder rejected the `+`, and the Tier-2 drift check reported both as
"cannot order versions (runner ?)" on every heartbeat.
"""

from __future__ import annotations

import importlib.util
import struct
import zlib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "amxx_version.py"


@pytest.fixture(scope="module")
def av():
    spec = importlib.util.spec_from_file_location("_amxx_version_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cells(text: str) -> bytes:
    return b"".join(bytes([ord(c), 0, 0, 0]) for c in text) + b"\0\0\0\0"


def _container(tmp_path: Path, *strings: str) -> str:
    image = b"\x11" * 64 + b"".join(_cells(s) for s in strings) + b"\x22" * 16
    blob = zlib.compress(image)
    header = struct.pack("<IHB", 0x414D5858, 0x0300, 1)
    section_off = len(header) + 17
    section = bytes([4]) + struct.pack("<IIII", len(blob), len(image), len(image), section_off)
    path = tmp_path / "plugin.amxx"
    path.write_bytes(header + section + blob)
    return str(path)


def test_positive_control_plain_version_is_read(av, tmp_path):
    p = _container(tmp_path, "KTP Practice Mode", "1.4.14", "Nein_")
    assert av.extract_version(p, "KTP Practice Mode") == "1.4.14"


@pytest.mark.parametrize("version", ["1.4.14+test", "2.11.1+test", "1.1.9-test", "2.7.28+pr16"])
def test_test_mode_suffixes_are_read(av, tmp_path, version):
    p = _container(tmp_path, "KTP Practice Mode", version, "Nein_")
    assert av.extract_version(p, "KTP Practice Mode") == version


def test_extract_for_basename_reads_a_plus_test_build(av, tmp_path):
    p = _container(tmp_path, "KTP Admin Audit", "2.11.1+test", "Nein_")
    assert av.extract_for_basename(p, "KTPAdminAudit.amxx") == "2.11.1+test"


@pytest.mark.parametrize("text", ["Nein_", "+test", "v1.4"])
def test_non_version_after_the_name_is_still_refused(av, tmp_path, text):
    p = _container(tmp_path, "KTP Practice Mode", text)
    assert av.extract_version(p, "KTP Practice Mode") is None


def test_not_a_container_reads_nothing(av, tmp_path):
    p = tmp_path / "x.amxx"
    p.write_bytes(b"not an amxx at all")
    assert av.extract_version(str(p), "KTP Practice Mode") is None
