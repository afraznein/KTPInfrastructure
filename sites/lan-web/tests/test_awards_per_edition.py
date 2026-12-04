"""The awards board's publish switch is one row per edition: a new event never
inherits the last one's, resetting for it leaves the archive's board alone, and
the old single row no longer publishes anything."""
import importlib.util
from pathlib import Path

from app import seeding
from test_award_board import EDITION as PAST, as_staff, board, board_db  # noqa: F401
from test_stats_per_edition import CURRENT, _running

ROOT = Path(__file__).resolve().parents[1]


def candidates(client, edition):
    return client.get(f"/api/awards/candidates?edition={edition}").json()


def _reset_tool():
    spec = importlib.util.spec_from_file_location("reset_tool", ROOT / "tools" / "reset_for_event.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── reading ──────────────────────────────────────────────────────────────
def test_awards_published_is_a_per_edition_flag():
    assert "awards_published" in seeding.PER_EDITION_FLAGS


def test_the_archives_board_is_public_on_its_own_row_while_the_new_event_waits(client, board_db, monkeypatch):
    _running(monkeypatch)
    board_db.flags[f"awards_published:{PAST}"] = "1"
    assert candidates(client, PAST)["published"] is True
    assert candidates(client, CURRENT) == {"published": False, "awards": []}


def test_publishing_the_new_event_does_not_touch_the_archive(client, board_db, monkeypatch):
    _running(monkeypatch)
    board_db.flags[f"awards_published:{CURRENT}"] = "1"
    assert candidates(client, PAST) == {"published": False, "awards": []}


def test_the_old_single_row_publishes_nothing(client, board_db, monkeypatch):
    _running(monkeypatch)
    board_db.flags["awards_published"] = "1"
    assert candidates(client, PAST) == {"published": False, "awards": []}
    assert candidates(client, CURRENT) == {"published": False, "awards": []}
    assert board(client) == {"published": False, "awards": []}


def test_the_staff_switch_writes_the_running_editions_row(client, board_db, monkeypatch):
    _running(monkeypatch)
    as_staff(board_db, client)
    client.post("/admin/publish", data={"flag": "awards_published", "publish": "1"},
                follow_redirects=False)
    assert [p for sql, p in board_db.writes if sql.startswith("INSERT INTO lan_settings")] == [
        (f"awards_published:{CURRENT}", "1")]
    [audit] = [p for sql, p in board_db.writes if sql.startswith("INSERT INTO lan_admin_audit")]
    assert (audit[2], audit[3]) == ("publish_flag", f"awards_published:{CURRENT}")


# ── the reset tool ───────────────────────────────────────────────────────
def test_the_reset_turns_off_only_the_running_editions_awards_row(monkeypatch):
    _running(monkeypatch)
    tool = _reset_tool()
    off = tool.switches_off()
    assert f"awards_published:{seeding.edition()}" in off
    assert "awards_published" not in off
    assert [k for k in off if k.startswith("awards_published")] == [f"awards_published:{seeding.edition()}"]


def test_the_reset_never_writes_the_old_single_awards_row(monkeypatch):
    _running(monkeypatch)
    written = {p[0] for sql, p in _reset_tool().statements() if sql.startswith("INSERT INTO lan_settings")}
    assert "awards_published" not in written and f"awards_published:{PAST}" not in written
    assert f"awards_published:{CURRENT}" in written


# ── the migration ────────────────────────────────────────────────────────
def test_the_migration_carries_the_flag_onto_2026_only_and_keeps_the_old_row():
    from migrate import split_statements
    sql = (ROOT / "migrations" / "0035_awards_published_per_edition.sql").read_text(encoding="utf-8")
    stmts = split_statements(sql)
    assert len(stmts) == 1
    flat = " ".join(stmts[0].split())
    assert flat.startswith("INSERT IGNORE INTO lan_settings")
    assert "'awards_published:philly-2026'" in flat and "WHERE s.k = 'awards_published'" in flat
    assert "denver" not in flat and "lan_teams" not in flat
    assert "DELETE" not in flat.upper() and "UPDATE" not in flat.upper()
