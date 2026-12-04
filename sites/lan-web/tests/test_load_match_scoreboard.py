"""The scoreboard loader writes the file's edition onto lan_matches, and that
column alone decides who may see the scoreboard, so a file for any edition but
the running one needs --edition to confirm it."""
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import load_match_scoreboard as loader  # noqa: E402

FILE = {"edition": "philly-2026", "matches": [
    {"match_key": "1785715972-KTP1", "day": "08-02", "map": "railroad2", "teams": ["A", "B"],
     "players": [{"steam_id": "0:1", "name": "p", "team": "A", "half": 1, "kills": 3}]}]}


@pytest.fixture
def running(monkeypatch):
    def use(name):
        monkeypatch.setattr(loader, "settings", replace(loader.settings, edition=name))
    return use


def test_a_file_for_another_edition_is_refused(running):
    running("denver-2027")
    with pytest.raises(ValueError, match="pass --edition philly-2026"):
        loader.load(FILE, dry_run=True)


def test_naming_the_files_edition_confirms_it(running):
    running("denver-2027")
    assert loader.load(FILE, dry_run=True, confirm_edition="philly-2026") == (1, 1)
    with pytest.raises(ValueError):
        loader.load(FILE, dry_run=True, confirm_edition="denver-2027")


def test_the_running_editions_file_needs_no_flag(running):
    running("philly-2026")
    assert loader.load(FILE, dry_run=True) == (1, 1)


def test_the_command_line_passes_the_confirmation(running, tmp_path, capsys):
    import json
    running("denver-2027")
    f = tmp_path / "s.json"
    f.write_text(json.dumps(FILE), encoding="utf-8")
    assert loader.main([str(f), "--dry-run"]) == 1
    assert "refused" in capsys.readouterr().out
    assert loader.main([str(f), "--dry-run", "--edition", "philly-2026"]) == 0
    assert loader.main([str(f), "--dry-run", "--edition=philly-2026"]) == 0
