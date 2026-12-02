"""The reset tool used to stand up a new edition: every reveal goes back behind
staff, this edition's stats switch included. Past editions' stats do not ride
that row, so turning it off cannot take the archive down."""
import importlib.util
import sys
from pathlib import Path

import pytest

from app import seeding

TOOL = Path(__file__).resolve().parent.parent / "tools" / "reset_for_event.py"


def _load():
    spec = importlib.util.spec_from_file_location("reset_for_event", TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reset_for_event"] = mod
    spec.loader.exec_module(mod)
    return mod


reset = _load()


def _switched_off(stmts):
    return {p[0] for sql, p in stmts if sql.startswith("INSERT INTO lan_settings")}


def test_every_publish_switch_is_turned_off():
    off = _switched_off(reset.statements())
    assert seeding.PUBLISH_FLAGS - seeding.PER_EDITION_FLAGS <= off
    assert f"stats_published:{reset.settings.edition}" in off


def test_only_this_editions_stats_row_is_touched():
    off = _switched_off(reset.statements())
    assert not [k for k in off if k.startswith("stats_published")
                and k != f"stats_published:{reset.settings.edition}"]


def test_both_polls_are_closed():
    assert {"poll_open", "map_skip_poll_open"} <= _switched_off(reset.statements())


def test_a_new_publish_flag_is_covered_without_editing_the_tool(monkeypatch):
    monkeypatch.setattr(seeding, "PUBLISH_FLAGS", seeding.PUBLISH_FLAGS | {"future_published"})
    assert "future_published" in _load().switches_off()


def test_the_veto_log_is_wiped_so_a_reused_match_key_starts_clean():
    assert "lan_veto" in reset.WIPE_TABLES


def test_the_active_draw_is_cleared():
    deleted = [p for sql, p in reset.statements() if sql.startswith("DELETE FROM lan_settings")]
    assert len(deleted) == 1 and "active_draw" in deleted[0]


@pytest.mark.parametrize("table", ["lan_players", "lan_teams"])
def test_check_ins_are_cleared_for_this_edition_only(table):
    hits = [(sql, p) for sql, p in reset.statements()
            if sql.startswith(f"UPDATE {table} SET checked_in_at=NULL")]
    assert len(hits) == 1
    sql, params = hits[0]
    assert "edition=%s" in sql and params == (reset.settings.edition,)


def test_the_dry_run_prints_each_switch_and_changes_nothing(fake_db, monkeypatch, capsys):
    stats = f"stats_published:{reset.settings.edition}"
    stored = {"seeding_results_published": "1", stats: "1", "poll_open": "0"}
    fake_db.add("FROM lan_settings WHERE k=%s",
                lambda p: {"v": stored[p[0]]} if p[0] in stored else None)
    fake_db.add("COUNT(*) AS c FROM", {"c": 0})
    monkeypatch.setattr(reset, "_upload_files", lambda: [])
    monkeypatch.setattr(sys, "argv", ["reset_for_event.py"])

    assert reset.main() == 0
    out = capsys.readouterr().out
    assert f"{'seeding_results_published':<36} 1 -> 0" in out
    assert f"{'schedule_sat_published':<36} (unset) -> 0" in out
    assert f"{stats:<36} 1 -> 0" in out
    for flag in seeding.PUBLISH_FLAGS:
        assert seeding.flag_key(flag) in out
    assert fake_db.writes == []
