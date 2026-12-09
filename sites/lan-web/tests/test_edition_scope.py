"""Rosters are kept between editions, so a team name or Discord link must be
unique within an edition and free across them.

The keys are read out of the migration and enforced by SQLite, and the rows are
written by the real registration routes, so a key or a write that loses the
edition fails here rather than at the next event's sign-up desk."""
import re
import sqlite3
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import auth, config, db
from app.routes import admin_routes
from conftest import as_mysql_errors, sign_in

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "0020_edition_scope.sql"
ME = 218890328273321984
RETURNING = 486227681885683721
OLD, NEW = "philly-2026", "philly-2027"


def _keys(table: str) -> dict:
    """{key name: column list} for the UNIQUE keys 0020 adds to `table`."""
    sql = MIGRATION.read_text(encoding="utf-8")
    keys = {}
    for block in re.findall(rf"ALTER TABLE {table}\b(.*?);", sql, re.S):
        for name, cols in re.findall(r"ADD UNIQUE KEY (\w+) \(([^)]*)\)", block):
            keys[name] = [c.strip() for c in cols.split(",")]
    return keys


def _fk(table: str) -> tuple[list, str, list]:
    sql = MIGRATION.read_text(encoding="utf-8")
    m = re.search(rf"ALTER TABLE {table}\b[^;]*FOREIGN KEY \(([^)]*)\)\s+REFERENCES (\w+) \(([^)]*)\)",
                  sql, re.S)
    assert m, "no composite foreign key in the migration"
    split = lambda s: [c.strip() for c in s.split(",")]
    return split(m.group(1)), m.group(2), split(m.group(3))


def test_the_migration_drops_the_all_edition_keys():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "DROP INDEX uq_lan_teams_name" in sql
    assert "DROP INDEX uq_lan_players_discord" in sql


def test_every_new_key_leads_with_the_edition():
    assert ["edition", "name"] in _keys("lan_teams").values()
    assert ["edition", "discord_id"] in _keys("lan_players").values()


def _schema() -> str:
    uniq = lambda t: "".join(f", UNIQUE ({', '.join(c)})" for c in _keys(t).values())
    cols, ref, refcols = _fk("lan_players")
    return f"""
    CREATE TABLE lan_teams (
      id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL,
      name TEXT NOT NULL, tag TEXT, seed INTEGER, checked_in_at TEXT,
      registered_by INTEGER, approved_at TEXT{uniq('lan_teams')});
    CREATE TABLE lan_players (
      id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, team_id INTEGER NOT NULL,
      discord_id INTEGER, discord_name TEXT, steam_id TEXT, display_name TEXT NOT NULL,
      is_captain INTEGER NOT NULL DEFAULT 0, is_sub INTEGER NOT NULL DEFAULT 0, checked_in_at TEXT{uniq('lan_players')},
      FOREIGN KEY ({', '.join(cols)}) REFERENCES {ref} ({', '.join(refcols)}) ON DELETE CASCADE);
    CREATE TABLE lan_admin_audit (
      id INTEGER PRIMARY KEY AUTOINCREMENT, actor, actor_name, action, target, old_value, new_value);
    CREATE TABLE lan_player_aliases (
      id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, player_id INTEGER NOT NULL,
      steam_id TEXT NOT NULL, revoked_at TEXT);
    """


class SqliteDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(_schema())

    def _run(self, sql, params):
        return as_mysql_errors(self.conn.execute, sql.replace("%s", "?").replace(" FOR UPDATE", ""),
                               tuple(params or ()))

    def query_one(self, sql, params=None):
        row = self._run(sql, params).fetchone()
        return dict(row) if row else None

    def query_all(self, sql, params=None):
        return [dict(r) for r in self._run(sql, params).fetchall()]

    def execute(self, sql, params=None):
        return self._run(sql, params).lastrowid

    def execute_all(self, statements):
        first = None
        self.conn.execute("BEGIN")
        try:
            for sql, params in statements:
                n = self._run(sql, params).lastrowid
                first = n if first is None else first
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")
        return first

    def seed_team(self, edition, name):
        return self.execute("INSERT INTO lan_teams (edition, name) VALUES (%s, %s)", (edition, name))

    def seed_player(self, edition, team_id, discord_id, name="p"):
        return self.execute(
            "INSERT INTO lan_players (edition, team_id, discord_id, display_name) VALUES (%s,%s,%s,%s)",
            (edition, team_id, discord_id, name))

    def count(self, table, **where):
        cond = " AND ".join(f"{k}=?" for k in where) or "1=1"
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {cond}",
                                 tuple(where.values())).fetchone()[0]


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    monkeypatch.setattr(auth, "require_admin", lambda request: ME)
    for mod in (auth, admin_routes):
        monkeypatch.setattr(mod, "settings", replace(config.settings, edition=NEW))
    return s


@pytest.fixture
def staff(client, sdb):
    sign_in(client, ME)
    return client


def post(c, path, **data):
    return c.post(path, data=data, follow_redirects=False)


def add_player(c, team_id, discord_id):
    return post(c, "/admin/player/add", team_id=str(team_id), display_name="returning",
                steam_id="0:1:1", discord_id=str(discord_id))


def test_a_returning_team_name_registers_under_the_new_edition(staff, sdb):
    sdb.seed_team(OLD, "Price is Right")
    assert post(staff, "/admin/team/add", name="Price is Right").status_code == 303
    assert sdb.count("lan_teams", name="Price is Right") == 2
    assert sdb.count("lan_teams", name="Price is Right", edition=NEW) == 1


def test_a_team_name_is_still_refused_twice_in_one_edition(staff, sdb):
    assert post(staff, "/admin/team/add", name="Price is Right").status_code == 303
    assert post(staff, "/admin/team/add", name="Price is Right").status_code == 400
    assert sdb.count("lan_teams", name="Price is Right") == 1
    assert sdb.count("lan_admin_audit") == 1          # the refused add left no record


def test_a_returning_discord_id_registers_under_the_new_edition(staff, sdb):
    old_team = sdb.seed_team(OLD, "Price is Right")
    sdb.seed_player(OLD, old_team, RETURNING)
    new_team = sdb.seed_team(NEW, "Price is Right")
    assert add_player(staff, new_team, RETURNING).status_code == 303
    assert sdb.count("lan_players", discord_id=RETURNING) == 2
    assert sdb.count("lan_players", discord_id=RETURNING, edition=NEW, team_id=new_team) == 1


def test_a_discord_id_is_still_refused_twice_in_one_edition(staff, sdb):
    a = sdb.seed_team(NEW, "Alpha")
    b = sdb.seed_team(NEW, "Bravo")
    assert add_player(staff, a, RETURNING).status_code == 303
    assert add_player(staff, b, RETURNING).status_code == 400
    assert sdb.count("lan_players", discord_id=RETURNING) == 1


def test_unlinked_players_do_not_collide(staff, sdb):
    team = sdb.seed_team(NEW, "Alpha")
    for _ in range(2):
        assert post(staff, "/admin/player/add", team_id=str(team), display_name="anon",
                    steam_id="0:1:1").status_code == 303
    assert sdb.count("lan_players", team_id=team) == 2


def test_a_player_cannot_be_registered_onto_a_past_editions_team(staff, sdb):
    old_team = sdb.seed_team(OLD, "Price is Right")
    assert add_player(staff, old_team, RETURNING).status_code == 400
    assert sdb.count("lan_players") == 0


def test_the_signed_in_identity_is_this_editions_roster_row(sdb):
    old_team = sdb.seed_team(OLD, "Old Team")
    sdb.seed_player(OLD, old_team, RETURNING, name="then")
    new_team = sdb.seed_team(NEW, "New Team")
    sdb.seed_player(NEW, new_team, RETURNING, name="now")
    ident = auth.current_identity(SimpleNamespace(session={auth.SESSION_ID: RETURNING}))
    assert (ident["team_name"], ident["display_name"]) == ("New Team", "now")


def test_a_past_edition_roster_alone_does_not_link_a_login(sdb):
    old_team = sdb.seed_team(OLD, "Old Team")
    sdb.seed_player(OLD, old_team, RETURNING)
    assert auth.current_identity(SimpleNamespace(session={auth.SESSION_ID: RETURNING})) is None
