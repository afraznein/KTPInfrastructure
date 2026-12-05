"""A full /tmp must not silence a crash report, or repeat one without bound.

The `.bt` sidecar was written before the post, so a core that filled /tmp made
that write raise and the crash was never posted. When only the `.reported` write
failed, nothing recorded the delivery and every five-minute scan posted again.
"""

from __future__ import annotations

import pytest

from tests.unit.test_crashreporter_bad_core import load_daemon


@pytest.fixture
def daemon(monkeypatch):
    mod = load_daemon()
    monkeypatch.setattr(mod, "core_is_complete", lambda core: True)
    monkeypatch.setattr(mod, "resolve_port", lambda pid, cache: 27015)
    monkeypatch.setattr(mod, "find_binary_for_port", lambda port: "/bin/true")
    monkeypatch.setattr(mod, "run_gdb", lambda binary, core: ("bt", ""))
    return mod


def _core(tmp_path):
    core = tmp_path / "core.hlds_linux.4242.1790000000"
    core.write_bytes(b"x")
    return core


def _posts(daemon, monkeypatch, outcome):
    posts = []

    def post(cfg, embed, ping_here):
        posts.append(embed)
        return outcome, None
    monkeypatch.setattr(daemon, "post_to_discord", post)
    return posts


def _full_tmp(daemon, monkeypatch, which):
    real = daemon.write_sidecar

    def write(path, text):
        if path.name.endswith(which):
            raise OSError(28, "No space left on device")
        real(path, text)
    monkeypatch.setattr(daemon, "write_sidecar", write)


def _process(daemon, core):
    daemon.process_core({"KTP_REGION": "ATL"}, core, {}, daemon.HerePingDeduper(), "ip")


def test_a_bt_that_cannot_be_written_does_not_cost_the_alert(daemon, monkeypatch, tmp_path):
    core = _core(tmp_path)
    posts = _posts(daemon, monkeypatch, daemon.POSTED)
    _full_tmp(daemon, monkeypatch, ".bt")
    _process(daemon, core)
    assert len(posts) == 1
    assert core.with_suffix(core.suffix + ".reported").exists()


def test_a_reported_that_cannot_be_written_does_not_repost(daemon, monkeypatch, tmp_path):
    core = _core(tmp_path)
    posts = _posts(daemon, monkeypatch, daemon.POSTED)
    _full_tmp(daemon, monkeypatch, ".reported")
    for _ in range(3):
        _process(daemon, core)
    assert len(posts) == 1


def test_failed_posts_stay_bounded_without_a_sidecar(daemon, monkeypatch, tmp_path):
    core = _core(tmp_path)
    posts = _posts(daemon, monkeypatch, daemon.FAILED)
    _full_tmp(daemon, monkeypatch, ".reported")
    for _ in range(daemon.MAX_POST_ATTEMPTS + 3):
        _process(daemon, core)
    assert len(posts) == daemon.MAX_POST_ATTEMPTS


def test_control_a_failed_post_with_a_sidecar_is_retried(daemon, monkeypatch, tmp_path):
    core = _core(tmp_path)
    posts = _posts(daemon, monkeypatch, daemon.FAILED)
    _process(daemon, core)
    _process(daemon, core)
    assert len(posts) == 2
