"""tools/reset_for_event.py is retired. It deleted every event table and upload,
the archive's included, and the event tables now carry their edition, so the
next event needs no wipe. It stays as a refusal so a deploy overwrites the old
copy on the server instead of leaving it runnable."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from app import db

TOOL = Path(__file__).resolve().parent.parent / "tools" / "reset_for_event.py"


def _load():
    spec = importlib.util.spec_from_file_location("reset_for_event", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_running_it_refuses_and_says_why(capsys, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the retired reset tool reached the database")
    for fn in ("query_one", "query_all", "execute", "execute_all", "get_conn"):
        monkeypatch.setattr(db, fn, boom)
    monkeypatch.setattr(sys, "argv", ["reset_for_event.py", "--yes"])
    assert _load().main() == 2
    err = capsys.readouterr().err
    assert "retired" in err and "LAN_EDITION" in err


def test_it_refuses_as_a_process_too():
    r = subprocess.run([sys.executable, "-I", str(TOOL), "--yes"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2
    assert "retired" in r.stderr


def test_it_no_longer_carries_any_delete():
    src = TOOL.read_text(encoding="utf-8")
    assert "DELETE" not in src.upper()
    assert "unlink" not in src and "import db" not in src and "from app" not in src
