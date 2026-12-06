"""tests/integration/_stage_manifest.py: version comparison for Tier 2 gates and pins.

The Tier 2 suite gates cases on the version the runner holds and pins each test
build's reported version. Both have to treat a test-build marker ("1.1.9-test",
"1.4.12+test") as its base version, or a correctly staged test build reads as
stale (gate) or as drift (pin).
"""

from __future__ import annotations

import pytest

from tests.integration import _stage_manifest as sm


@pytest.mark.parametrize("version, expected", [
    ("1.1.9-test", (1, 1, 9)),
    ("1.4.12+test", (1, 4, 12)),
    ("1.4.12", (1, 4, 12)),
    ("0.10.150", (0, 10, 150)),
    ("5.29.0.369-ktp", (5, 29, 0, 369)),
    ("2.10.0", (2, 10, 0)),
])
def test_as_tuple_takes_each_parts_leading_digits(version, expected):
    assert sm.as_tuple(version) == expected


@pytest.mark.parametrize("version, expected", [
    ("", (0,)),
    (None, (0,)),
    ("x.y", (0, 0)),
    ("v1.2", (0, 2)),
])
def test_as_tuple_part_without_leading_digits_is_zero(version, expected):
    assert sm.as_tuple(version) == expected


def test_test_suffixed_build_is_not_below_its_own_floor():
    # The reported defect: "1.1.9-test" read as (1, 1, 0) and sorted below 1.1.7.
    assert sm.as_tuple("1.1.9-test") >= sm.as_tuple("1.1.7")
    assert sm.as_tuple("1.4.12+test") >= sm.as_tuple("1.4.12")


def test_numeric_order_not_string_order():
    assert sm.as_tuple("0.10.10") > sm.as_tuple("0.10.9")
    assert sm.as_tuple("1.4.12-test") > sm.as_tuple("1.4.9")


def test_a_real_older_build_still_gates_out():
    assert sm.as_tuple("1.1.5") < sm.as_tuple("1.1.7")
    assert sm.as_tuple("1.4.11+test") < sm.as_tuple("1.4.12")


@pytest.mark.parametrize("reported, expected", [
    ("1.4.12", "1.4.12"),
    ("1.4.12+test", "1.4.12"),
    ("1.4.12-test", "1.4.12"),
    ("1.4.12+TEST", "1.4.12"),
    ("1.4.12+test", "1.4.12+test"),
    ("1.4.12", "1.4.12+test"),
])
def test_same_build_version_accepts_a_test_marker(reported, expected):
    assert sm.same_build_version(reported, expected)


@pytest.mark.parametrize("reported, expected", [
    ("1.4.11+test", "1.4.12"),   # wrong base, marker or not
    ("1.4.11", "1.4.12"),
    ("1.4.120", "1.4.12"),       # a prefix is not a match
    ("1.4.12-rc1", "1.4.12"),    # only the test marker is tolerated
    ("1.4.12+testing", "1.4.12"),
    ("+test", ""),               # nothing left to compare
    ("", ""),
])
def test_same_build_version_rejects_a_wrong_base(reported, expected):
    assert not sm.same_build_version(reported, expected)
