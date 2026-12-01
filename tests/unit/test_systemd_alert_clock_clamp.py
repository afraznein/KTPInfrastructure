"""ktp-systemd-alert: a last-post stamp from the future cannot silence a unit.

If the clock steps back after a post, `now - last_post` goes negative and stays
under the cooldown until the clock catches up, so every failure of that unit in
the meantime is suppressed. The stamp is clamped to now, so the ordinary
cooldown applies and then the next failure posts.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ktp-systemd-alert.py"


@pytest.fixture
def mod():
    spec = importlib.util.spec_from_file_location("ktp_systemd_alert_clamp", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_stamp_is_clamped_to_now(mod):
    assert mod.last_post_stamp({"last_post": 2_000}, 1_000) == 1_000
    assert mod.last_post_stamp({"last_post": 500}, 1_000) == 500
    assert mod.last_post_stamp({}, 1_000) == 0
    assert mod.last_post_stamp({"last_post": "junk"}, 1_000) == 0


def run_main(mod, monkeypatch, tmp_path, now, posts):
    monkeypatch.setattr(mod, "COOLDOWN_STATE", str(tmp_path / "cooldown.json"))
    monkeypatch.setattr(mod.time, "time", lambda: now)
    monkeypatch.setattr(mod, "collect_unit_state", lambda unit: {})
    monkeypatch.setattr(mod, "build_embed", lambda unit, state: {"title": unit})
    monkeypatch.setattr(mod, "append_alert_log", lambda *a, **k: None)
    monkeypatch.setattr(mod, "load_relay_conf", lambda *a, **k: {"RELAY_URL": "u", "AUTH_SECRET": "s"})

    def post(embed, channel, url, secret):
        posts.append(embed["title"])
        return True, "ok"
    monkeypatch.setattr(mod, "post_to_discord", post)
    monkeypatch.setattr(sys, "argv", ["ktp-systemd-alert", "x.service", "--cooldown", "900",
                                      "--alert-log", str(tmp_path / "alert.log")])
    return mod.main()


def test_a_future_stamp_suppresses_for_one_cooldown_not_until_the_clock_catches_up(mod, monkeypatch, tmp_path):
    now = 1_800_000_000
    (tmp_path / "cooldown.json").write_text(
        json.dumps({"x.service": {"last_post": now + 86_400, "suppressed": 0}}), encoding="utf-8")
    posts = []
    assert run_main(mod, monkeypatch, tmp_path, now, posts) == 0
    assert posts == []
    saved = json.loads((tmp_path / "cooldown.json").read_text(encoding="utf-8"))
    assert saved["x.service"]["last_post"] == now, "the future stamp was kept"

    assert run_main(mod, monkeypatch, tmp_path, now + 901, posts) == 0
    assert posts == ["x.service"], "still suppressed a day early"


def test_an_ordinary_cooldown_still_suppresses(mod, monkeypatch, tmp_path):
    now = 1_800_000_000
    (tmp_path / "cooldown.json").write_text(
        json.dumps({"x.service": {"last_post": now - 60, "suppressed": 0}}), encoding="utf-8")
    posts = []
    run_main(mod, monkeypatch, tmp_path, now, posts)
    assert posts == []
