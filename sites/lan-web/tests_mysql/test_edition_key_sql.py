"""0041 run as written against real MySQL: denver-2027 rows move to philly-2027,
the cascades carry rosters, a second run changes nothing, and a different
philly-2027 record makes it refuse with nothing moved."""
import datetime
from pathlib import Path

import pymysql
import pytest

from app import db
from migrate import connect, split_statements
from mysql_helpers import make_player, make_team, one

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "0041_philly_2027_edition_key.sql"
OLD, NEW = "denver-2027", "philly-2027"
SETTINGS = [f"terms:{OLD}:seats", f"stats_published:{OLD}", f"terms:{NEW}:seats",
            f"stats_published:{NEW}"]
DAY = datetime.date(2027, 6, 12)


def _apply():
    conn = connect()
    try:
        with conn.cursor() as cur:
            for stmt in split_statements(MIGRATION.read_text(encoding="utf-8")):
                cur.execute(stmt)
    finally:
        conn.close()


def _clear():
    db.execute("DELETE FROM lan_match_reports WHERE edition IN (%s,%s)", (OLD, NEW))
    db.execute("DELETE FROM lan_report_batches WHERE edition IN (%s,%s)", (OLD, NEW))
    db.execute("DELETE FROM lan_editions WHERE edition IN (%s,%s)", (OLD, NEW))
    db.execute("DELETE FROM lan_settings WHERE k IN (" + ",".join(["%s"] * len(SETTINGS)) + ")",
               tuple(SETTINGS))


@pytest.fixture
def seeded():
    _clear()
    team = make_team("Philly Five", edition=OLD)
    make_player(team, "cap", "STEAM_0:1:4101", 4101, edition=OLD)
    make_player(team, "second", "STEAM_0:1:4102", 4102, edition=OLD)
    db.execute("INSERT INTO lan_editions (edition, name, timezone) VALUES (%s,%s,%s)",
               (OLD, "Philly 2027", "America/New_York"))
    db.execute("INSERT INTO lan_settings (k, v) VALUES (%s,'40'), (%s,'0')",
               (f"terms:{OLD}:seats", f"stats_published:{OLD}"))
    db.execute("INSERT INTO lan_report_batches (edition, day, matches) VALUES (%s,%s,1)", (OLD, DAY))
    db.execute("INSERT INTO lan_match_reports (match_key, edition, day, map_name, team_a, team_b, "
               "contract_version, payload, payload_sha256) "
               "VALUES ('t41-m1', %s, %s, 'dod_anzio', 'A', 'B', 'v1', '{}', %s)",
               (OLD, DAY, "0" * 64))
    yield team
    _clear()


def _count(table, ed):
    return one(f"SELECT COUNT(*) AS c FROM {table} WHERE edition=%s", ed)["c"]


def test_every_row_moves_and_a_second_run_is_a_no_op(seeded):
    _apply()
    for table, n in (("lan_teams", 1), ("lan_players", 2), ("lan_editions", 1),
                     ("lan_report_batches", 1), ("lan_match_reports", 1)):
        assert _count(table, OLD) == 0, table
        assert _count(table, NEW) == n, table
    assert one("SELECT team_id FROM lan_players WHERE discord_id=4101")["team_id"] == seeded
    assert one("SELECT name FROM lan_editions WHERE edition=%s", NEW)["name"] == "Philly 2027"
    assert one("SELECT v FROM lan_settings WHERE k=%s", f"terms:{NEW}:seats")["v"] == "40"
    assert one("SELECT v FROM lan_settings WHERE k=%s", f"stats_published:{NEW}")["v"] == "0"
    assert one("SELECT COUNT(*) AS c FROM lan_settings WHERE k LIKE %s", f"%{OLD}%")["c"] == 0
    _apply()
    assert _count("lan_players", NEW) == 2 and _count("lan_teams", NEW) == 1
    assert one("SELECT COUNT(*) AS c FROM lan_settings WHERE k LIKE %s", f"%{NEW}%")["c"] == 2


def test_a_different_record_on_the_new_key_refuses_and_moves_nothing(seeded):
    db.execute("INSERT INTO lan_editions (edition, name) VALUES (%s,%s)", (NEW, "Something else"))
    with pytest.raises(pymysql.err.IntegrityError, match="lan_editions philly-2027 row differs"):
        _apply()
    assert _count("lan_teams", OLD) == 1 and _count("lan_players", OLD) == 2
    assert _count("lan_editions", OLD) == 1
    assert one("SELECT v FROM lan_settings WHERE k=%s", f"terms:{OLD}:seats")["v"] == "40"


def test_a_different_setting_on_the_new_key_refuses(seeded):
    db.execute("INSERT INTO lan_settings (k, v) VALUES (%s,'12')", (f"terms:{NEW}:seats",))
    with pytest.raises(pymysql.err.IntegrityError, match="lan_settings philly-2027 value differs"):
        _apply()
    assert _count("lan_teams", OLD) == 1


def test_an_identical_twin_on_the_new_key_is_merged(seeded):
    db.execute("INSERT INTO lan_editions (edition, name, timezone) VALUES (%s,%s,%s)",
               (NEW, "Philly 2027", "America/New_York"))
    db.execute("INSERT INTO lan_settings (k, v) VALUES (%s,'40')", (f"terms:{NEW}:seats",))
    _apply()
    assert _count("lan_editions", OLD) == 0 and _count("lan_editions", NEW) == 1
    assert one("SELECT COUNT(*) AS c FROM lan_settings WHERE k LIKE %s", f"terms:%{OLD}%")["c"] == 0
    assert _count("lan_teams", NEW) == 1
