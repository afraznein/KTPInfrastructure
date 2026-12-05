"""hltv-api: a failed journalctl is an error, 27044 is refused, and the log is not buffered.

A non-zero journalctl with empty stdout used to fall through to "process up, not
recording", which KTPHLTVRecorder reads as a proxy that silently stopped recording.
"""
import importlib.util
import os
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "hltv-api.py.example"


def _load(monkeypatch):
    monkeypatch.setenv("HLTV_API_KEY", "test-key-not-real")
    monkeypatch.delenv("HLTV_API_KEY_PREVIOUS", raising=False)
    loader = SourceFileLoader("_hltv_api_state_ports", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _fake_run(returncode, stdout):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")
    return run


def test_failed_journalctl_is_an_error_not_idle(monkeypatch):
    mod = _load(monkeypatch)
    monkeypatch.setattr(mod.subprocess, "run", _fake_run(1, ""))
    state = mod._scan_journal(27020)
    assert state["error"] == "journalctl exit 1"
    assert state["recording"] is False


def test_clean_empty_journal_is_still_idle(monkeypatch):
    mod = _load(monkeypatch)
    monkeypatch.setattr(mod.subprocess, "run", _fake_run(0, ""))
    state = mod._scan_journal(27020)
    assert "error" not in state
    assert state["recording"] is False and state["process_running"] is True


def test_retired_port_is_refused(monkeypatch):
    mod = _load(monkeypatch)
    assert 27020 in mod.VALID_PORTS and 27043 in mod.VALID_PORTS
    assert 27044 not in mod.VALID_PORTS


def test_stdout_is_line_buffered_under_a_pipe():
    code = (
        "import importlib.util, sys\n"
        "from importlib.machinery import SourceFileLoader\n"
        "before = sys.stdout.line_buffering\n"
        f"loader = SourceFileLoader('m', {str(SCRIPT)!r})\n"
        "spec = importlib.util.spec_from_loader(loader.name, loader)\n"
        "loader.exec_module(importlib.util.module_from_spec(spec))\n"
        "print(before, sys.stdout.line_buffering)\n"
    )
    env = dict(os.environ, HLTV_API_KEY="test-key-not-real")
    env.pop("HLTV_API_KEY_PREVIOUS", None)
    env.pop("PYTHONUNBUFFERED", None)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, env=env, timeout=30, check=True).stdout.split()
    assert out == ["False", "True"]
