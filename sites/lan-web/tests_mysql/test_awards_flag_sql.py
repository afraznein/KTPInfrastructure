"""0035 run as written against real MySQL: the single awards flag is copied
onto philly-2026 only, an existing row is kept, and the old row stays."""
from pathlib import Path

from app import db, seeding
from migrate import split_statements
from mysql_helpers import one

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "0035_awards_published_per_edition.sql"
KEYS = ["awards_published", "awards_published:philly-2026", "awards_published:philly-2027"]


def _apply():
    with db.get_conn() as conn, conn.cursor() as cur:
        for stmt in split_statements(MIGRATION.read_text(encoding="utf-8")):
            cur.execute(stmt)


def _clear():
    db.execute("DELETE FROM lan_settings WHERE k IN (" + ",".join(["%s"] * len(KEYS)) + ")",
               tuple(KEYS))


def test_the_flag_is_carried_onto_2026_only_and_the_old_row_kept():
    _clear()
    seeding.set_setting("awards_published", "1")
    try:
        _apply()
        assert seeding.get_setting("awards_published:philly-2026") == "1"
        assert seeding.get_setting("awards_published:philly-2027") is None
        assert seeding.get_setting("awards_published") == "1"
        assert seeding.is_published("awards_published", "philly-2026")
        assert not seeding.is_published("awards_published", "philly-2027")
        seeding.set_setting("awards_published:philly-2026", "0")
        _apply()
        assert seeding.get_setting("awards_published:philly-2026") == "0"
    finally:
        _clear()


def test_with_no_old_row_nothing_is_inserted():
    _clear()
    try:
        _apply()
        assert one("SELECT COUNT(*) AS c FROM lan_settings WHERE k LIKE %s",
                   "awards\_published%")["c"] == 0
    finally:
        _clear()
