"""0029 run as written against real MySQL: the single stats flag is copied to
each edition's row, an existing row is kept, and the old row stays."""
from pathlib import Path

from app import db, seeding
from migrate import split_statements
from mysql_helpers import EDITION, make_team, one

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "0029_stats_published_per_edition.sql"
TEAM_EDITION = "test-ed-2099"
KEYS = ["stats_published", "stats_published:philly-2026", "stats_published:philly-2027",
        f"stats_published:{TEAM_EDITION}"]


def _apply():
    with db.get_conn() as conn, conn.cursor() as cur:
        for stmt in split_statements(MIGRATION.read_text(encoding="utf-8")):
            cur.execute(stmt)


def _clear():
    db.execute("DELETE FROM lan_settings WHERE k IN (" + ",".join(["%s"] * len(KEYS)) + ")",
               tuple(KEYS))


def test_the_flag_is_carried_to_every_known_edition_and_an_existing_row_kept():
    _clear()
    make_team("Future", edition=TEAM_EDITION)
    seeding.set_setting("stats_published", "1")
    seeding.set_setting("stats_published:philly-2026", "0")
    try:
        _apply()
        assert seeding.get_setting("stats_published:philly-2027") == "1"
        assert seeding.get_setting(f"stats_published:{TEAM_EDITION}") == "1"
        assert seeding.get_setting("stats_published:philly-2026") == "0"
        assert seeding.get_setting("stats_published") == "1"
        assert seeding.is_published("stats_published", "philly-2027")
        _apply()
        assert one("SELECT COUNT(*) AS c FROM lan_settings WHERE k LIKE %s",
                   "stats\\_published:%")["c"] == 3
    finally:
        _clear()


def test_with_no_old_row_nothing_is_inserted():
    _clear()
    make_team("Alpha", edition=EDITION)
    try:
        _apply()
        assert one("SELECT COUNT(*) AS c FROM lan_settings WHERE k LIKE %s",
                   "stats\\_published%")["c"] == 0
    finally:
        _clear()
