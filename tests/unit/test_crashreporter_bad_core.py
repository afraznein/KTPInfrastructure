"""One bad core must not take the crashreporter down for good.

The daemon caught only gdb's timeout. Anything else raised inside process_core --
a full /tmp on the sidecar write, gdb missing, output that would not decode -- and
under systemd's StartLimitBurst the restart loop met the same core every time and
ended `failed`, so every later crash went unreported. A sidecar write cut short
left a truncated `.reported`, which the daemon reads as already handled.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DAEMON = REPO / "monitoring" / "crashreporter" / "report_core.py"


def load_daemon():
    if "requests" not in sys.modules:
        stub = types.ModuleType("requests")
        stub.RequestException = type("RequestException", (Exception,), {})
        stub.post = lambda *a, **k: None
        sys.modules["requests"] = stub
    spec = importlib.util.spec_from_file_location("ktp_report_core_badcore", DAEMON)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def daemon():
    return load_daemon()


def test_a_raising_core_is_skipped_and_the_scan_continues(daemon, monkeypatch, tmp_path, capsys):
    bad = tmp_path / "core.hlds_linux.111.1790000000"
    good = tmp_path / "core.hlds_linux.222.1790000001"
    bad.write_bytes(b"x")
    good.write_bytes(b"x")
    seen = []

    def fake_process(cfg, core, *_):
        seen.append(core.name)
        if core == bad:
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(daemon, "CORE_DIR", tmp_path)
    monkeypatch.setattr(daemon, "process_core", fake_process)
    daemon.scan_existing({}, {}, None, "ip")
    assert sorted(seen) == sorted([bad.name, good.name])
    err = capsys.readouterr().err
    assert "processing %s failed" % bad.name in err
    assert "No space left on device" in err


def test_gdb_that_cannot_run_is_a_result_not_a_crash(daemon, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "gdb")
    monkeypatch.setattr(daemon.subprocess, "run", boom)
    out, err = daemon.run_gdb("/bin/true", tmp_path / "core.x.1.2")
    assert out == ""
    assert "gdb could not run" in err


def test_gdb_output_is_decoded_with_replacement(daemon, monkeypatch, tmp_path):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(argv, 0, stdout="bt", stderr="")
    monkeypatch.setattr(daemon.subprocess, "run", fake_run)
    daemon.run_gdb("/bin/true", tmp_path / "core.x.1.2")
    assert seen.get("errors") == "replace"


def test_sidecar_write_is_atomic(daemon, monkeypatch, tmp_path):
    target = tmp_path / "core.hlds_linux.1.2.reported"
    target.write_text(json.dumps({"discord_posted": False, "post_attempts": 1}), encoding="utf-8")
    real_write = Path.write_text

    def short_write(self, text, *a, **k):
        real_write(self, text[:5], *a, **k)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(Path, "write_text", short_write)
    with pytest.raises(OSError):
        daemon.write_sidecar(target, json.dumps({"discord_posted": True}))
    monkeypatch.setattr(Path, "write_text", real_write)
    # The previous sidecar is intact and no temp file is left to be mistaken for anything.
    assert json.loads(target.read_text(encoding="utf-8"))["post_attempts"] == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == [target.name]


def test_sidecar_temp_name_is_not_a_core_name(daemon, tmp_path):
    target = tmp_path / "core.hlds_linux.1.2.reported"
    daemon.write_sidecar(target, "{}")
    assert target.read_text(encoding="utf-8") == "{}"
    assert list(tmp_path.glob(daemon.CORE_GLOB)) == [target]


def test_inotify_watches_close_write_only():
    src = DAEMON.read_text(encoding="utf-8")
    line = [l for l in src.splitlines() if '"inotifywait"' in l][0]
    assert '"close_write"' in line
    assert '"create"' not in line


def test_the_event_loop_uses_the_isolated_call():
    src = DAEMON.read_text(encoding="utf-8")
    main = src[src.index("def main()"):]
    assert "process_core(" not in main.replace("process_core_safely(", "")
