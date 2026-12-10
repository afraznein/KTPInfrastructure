"""The scoreboard loader writes the file's edition onto lan_matches, and that
column alone decides who may see the scoreboard, so a file for any edition but
the running one needs --edition to confirm it."""
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import load_match_scoreboard as loader  # noqa: E402

REAL_EDITION_STATE = loader.edition_state

FILE = {"edition": "philly-2026", "matches": [
    {"match_key": "1785715972-KTP1", "day": "08-02", "map": "railroad2", "teams": ["A", "B"],
     "players": [{"steam_id": "0:1", "name": "p", "team": "A", "half": 1, "kills": 3}]}]}


@pytest.fixture(autouse=True)
def stored(monkeypatch):
    """What the database holds per edition: (report batches, scoreboard matches).
    By default the file's edition is the 2026 record, as it is in production."""
    state = {"philly-2026": (0, 56)}
    monkeypatch.setattr(loader, "edition_state", lambda e: state.get(e, (0, 0)))
    return state


@pytest.fixture
def running(monkeypatch):
    def use(name):
        monkeypatch.setattr(loader, "settings", replace(loader.settings, edition=name))
    return use


def test_a_file_for_another_edition_is_refused(running):
    running("philly-2027")
    with pytest.raises(ValueError, match="pass --edition philly-2026"):
        loader.load(FILE, dry_run=True)


def test_naming_the_files_edition_confirms_it(running):
    running("philly-2027")
    assert loader.load(FILE, dry_run=True, confirm_edition="philly-2026") == (1, 1)
    with pytest.raises(ValueError):
        loader.load(FILE, dry_run=True, confirm_edition="philly-2027")


def test_the_running_editions_file_needs_no_flag(running):
    running("philly-2026")
    assert loader.load(FILE, dry_run=True) == (1, 1)


def test_the_command_line_passes_the_confirmation(running, tmp_path, capsys):
    import json
    running("philly-2027")
    f = tmp_path / "s.json"
    f.write_text(json.dumps(FILE), encoding="utf-8")
    assert loader.main([str(f), "--dry-run"]) == 1
    assert "refused" in capsys.readouterr().out
    assert loader.main([str(f), "--dry-run", "--edition", "philly-2026"]) == 0
    assert loader.main([str(f), "--dry-run", "--edition=philly-2026"]) == 0


def test_reloading_the_2026_record_is_allowed(running):
    running("philly-2026")
    assert loader.load(FILE, dry_run=True) == (1, 1)


def test_an_edition_with_a_report_batch_is_refused(running, stored):
    running("philly-2026")
    stored["philly-2026"] = (1, 56)
    with pytest.raises(ValueError, match="match-report batch"):
        loader.load(FILE, dry_run=True)


def test_a_new_edition_is_refused_even_when_it_is_the_running_one(running):
    running("philly-2027")
    later = {**FILE, "edition": "philly-2027"}
    with pytest.raises(ValueError, match="takes no new editions"):
        loader.load(later, dry_run=True)
    with pytest.raises(ValueError, match="takes no new editions"):
        loader.load(later, dry_run=True, confirm_edition="philly-2027")


def test_the_refusal_comes_before_any_write(running, stored, monkeypatch):
    running("philly-2026")
    stored["philly-2026"] = (2, 56)

    def no_connection():
        raise AssertionError("opened a write connection")
    monkeypatch.setattr(loader.db, "get_conn", no_connection)
    with pytest.raises(ValueError):
        loader.load(FILE, dry_run=False)


def test_edition_state_reads_both_tables_for_that_edition(monkeypatch):
    seen = []

    def query_one(sql, params):
        seen.append((sql, params))
        return {"batches": 3, "matches": 0}
    monkeypatch.setattr(loader.db, "query_one", query_one)
    assert REAL_EDITION_STATE("philly-2027") == (3, 0)
    [(sql, params)] = seen
    assert "FROM lan_report_batches WHERE edition=%s" in sql
    assert "FROM lan_matches WHERE edition=%s" in sql
    assert params == ("philly-2027", "philly-2027")
