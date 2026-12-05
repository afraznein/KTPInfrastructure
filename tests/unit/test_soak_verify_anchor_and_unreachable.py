"""ktp-soak-verify: one zone-aware matchday anchor, an uncounted check is not GREEN,
and an unreachable instance after the nightly is RED.

The post-matchday windows hardcoded 16:00 UTC and a four-hour offset, which is an
hour off for half the year, and handed a UTC wall time to `find` as local time.
"""
import importlib.util
import json
import os
import pathlib
import re
import sys
from datetime import datetime, timezone

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-soak-verify.py"


@pytest.fixture
def soak(monkeypatch):
    monkeypatch.setenv("KTP_RCON_PASSWORD", "zqwbw-fake-rcon")
    spec = importlib.util.spec_from_file_location("_ktp_soak_anchor", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("now,anchor_utc", [
    # Monday morning in winter: Sunday 12:00 EST is 17:00 UTC.
    (datetime(2026, 11, 30, 13, 0, tzinfo=timezone.utc), datetime(2026, 11, 29, 17, 0)),
    # Monday morning in summer: Sunday 12:00 EDT is 16:00 UTC.
    (datetime(2026, 7, 6, 13, 0, tzinfo=timezone.utc), datetime(2026, 7, 5, 16, 0)),
    # Sunday before noon ET still belongs to the previous week.
    (datetime(2026, 11, 29, 16, 30, tzinfo=timezone.utc), datetime(2026, 11, 22, 17, 0)),
    # Sunday just after noon ET is this week's.
    (datetime(2026, 11, 29, 17, 30, tzinfo=timezone.utc), datetime(2026, 11, 29, 17, 0)),
])
def test_matchday_anchor_is_sunday_noon_eastern(soak, now, anchor_utc):
    a = soak.matchday_anchor(now)
    assert a.astimezone(timezone.utc).replace(tzinfo=None) == anchor_utc
    assert (a.hour, a.weekday()) == (12, 6)


def test_every_window_uses_the_same_absolute_anchor(soak, monkeypatch):
    seen = []

    def sh(cmd, timeout=30, env=None):
        seen.append(cmd)
        return 0, "0\n" + soak._FIRST_STAGE + "0", ""

    monkeypatch.setattr(soak, "sh", sh)
    soak.suite_post_matchday()
    anchors = set()
    for cmd in seen:
        anchors.update(re.findall(r'--since "([^"]+)"', cmd))
        anchors.update(re.findall(r"-newermt ['\"]([^'\"]+)['\"]", cmd))
    assert len(anchors) == 1, anchors
    assert re.fullmatch(r"@\d{10}", anchors.pop())


def test_a_count_that_never_came_back_is_red_not_green(soak, monkeypatch):
    def sh(cmd, timeout=30, env=None):
        if "wc -l" in cmd:
            return -1, "", f"timeout after {timeout}s"
        return 0, "", ""

    monkeypatch.setattr(soak, "sh", sh)
    result = soak.suite_post_matchday()
    by_name = {c.name: c for c in result.checks}
    for name in ("Recording-loss / abandon warnings", "No errors in journal",
                 "No double-friendly demos (1.5.11 regression check)"):
        assert by_name[name].status == soak.Status.RED, by_name[name]
        assert "could not count" in by_name[name].summary


def _post_restart(soak, monkeypatch, tmp_path, instances):
    monkeypatch.setattr(soak, "VERIFY_OUT_DIR", str(tmp_path))
    report = {
        "reference": {"manifest_size": 10, "label": "ATL1", "host": "h", "port": 27015},
        "check_runtime": True,
        "counts": {},
        "instances": instances,
    }

    def sh(cmd, timeout=30, env=None):
        out = re.search(r"--out (\S+)", cmd).group(1)
        pathlib.Path(out).write_text(json.dumps(report), encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(soak, "sh", sh)
    return soak.suite_post_restart()


def test_an_unreachable_instance_is_red(soak, monkeypatch, tmp_path):
    result = _post_restart(soak, monkeypatch, tmp_path, {
        "ATL1": {"status": "green", "runtime_count": 3},
        "NY2": {"status": "unreachable"},
    })
    check = next(c for c in result.checks if c.name == "Unreachable instances")
    assert check.status == soak.Status.RED
    assert result.overall == soak.Status.RED, "--quiet-yellow would have hidden it"


def test_the_verify_report_file_is_removed(soak, monkeypatch, tmp_path):
    _post_restart(soak, monkeypatch, tmp_path, {"ATL1": {"status": "green",
                                                         "runtime_count": 3}})
    assert list(tmp_path.glob("verify_deploy_*.json")) == []


# -- a count whose first stage failed is not a zero -------------------------------

needs_posix_shell = pytest.mark.skipif(os.name == "nt", reason="sh() runs /bin/sh")


@needs_posix_shell
def test_a_failed_find_is_not_counted_as_zero(soak, tmp_path):
    missing = tmp_path / "no-such-dir"
    assert soak.count_of(f"find {missing} -name '*.dem' 2>/dev/null | wc -l") is None


@needs_posix_shell
def test_control_a_real_count_and_an_empty_grep_still_count(soak, tmp_path):
    (tmp_path / "a.dem").write_text("x")
    (tmp_path / "b.dem").write_text("x")
    assert soak.count_of(f"find {tmp_path} -name '*.dem' 2>/dev/null | wc -l") == 2
    assert soak.count_of("printf 'ok\n' | grep -c nothing-here | wc -l") == 1
    assert soak.count_of("printf 'ok\n' | grep nothing-here | wc -l") == 0
