"""Rosters are kept between editions, so everything built from the field (the
Saturday draw, the seeding poll, the Sunday bracket) must read only the current
edition's teams. A past edition's seeded teams sitting in the same table must
never reach the next event's schedule."""
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from app import bracket, config, db, seeding
from app import schedule as sched


@pytest.fixture(autouse=True)
def _no_roster_minimum(monkeypatch):
    """These fields are teams without players; the seeding minimum is held in test_roster_window."""
    from app import registration
    monkeypatch.setattr(registration, "min_roster", lambda: 0)

OLD, NEW = "philly-2026", "philly-2027"

SCHEMA = """
CREATE TABLE lan_teams (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, name TEXT NOT NULL,
  tag TEXT, seed INTEGER, checked_in_at TEXT, registered_by INTEGER, approved_at TEXT,
  UNIQUE (edition, name));
CREATE TABLE lan_schedule (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL DEFAULT 'philly-2026', round INTEGER, station INTEGER, map TEXT,
  status TEXT, team_a_id INTEGER, team_b_id INTEGER, score_a INTEGER, score_b INTEGER,
  winner_team_id INTEGER);
CREATE TABLE lan_bracket (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL DEFAULT 'philly-2026', bracket TEXT, mkey TEXT, stage TEXT, slot INTEGER,
  source_a TEXT, source_b TEXT, team_a_id INTEGER, team_b_id INTEGER, status TEXT,
  score_a INTEGER, score_b INTEGER, winner_team_id INTEGER, station INTEGER, map TEXT);
CREATE TABLE lan_seed_ballots (
  voting_team_id INTEGER, ranked_team_id INTEGER, rank_pos INTEGER, submitted_by INTEGER);
CREATE TABLE lan_settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE lan_veto (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL DEFAULT 'philly-2026', mkey TEXT, step_no INTEGER, actor TEXT,
  action TEXT, map TEXT, side TEXT, by_discord INTEGER, UNIQUE (edition, mkey, step_no));
"""


def _sqlite(sql: str) -> str:
    return (sql.replace("%s", "?").replace(" FOR UPDATE", "")
            .replace("ON DUPLICATE KEY UPDATE v=VALUES(v)", "ON CONFLICT(k) DO UPDATE SET v=excluded.v"))


def _field(value, *options):
    return options.index(value) + 1 if value in options else 0


class Cursor:
    def __init__(self, conn):
        self.c = conn.cursor()

    def execute(self, sql, params=None):
        return self.c.execute(_sqlite(sql), tuple(params or ()))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Conn:
    def __init__(self, conn):
        self.conn = conn

    def cursor(self):
        return Cursor(self.conn)


class SqliteDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("FIELD", -1, _field)
        self.conn.executescript(SCHEMA)

    def _run(self, sql, params):
        return self.conn.execute(_sqlite(sql), tuple(params or ()))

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

    @contextmanager
    def get_conn(self):
        yield Conn(self.conn)

    def field(self, edition, n, seeded=True):
        return [self.execute("INSERT INTO lan_teams (edition, name, seed) VALUES (%s, %s, %s)",
                             (edition, f"{edition} team {s}", s if seeded else None))
                for s in range(1, n + 1)]

    def ids(self, sql):
        return {v for r in self.conn.execute(sql).fetchall() for v in r if v is not None}


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    for fn in ("query_one", "query_all", "execute", "execute_all", "get_conn"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def edition(monkeypatch):
    def use(name):
        monkeypatch.setattr(config, "settings", replace(config.settings, edition=name))
    return use


def test_a_past_editions_seeded_teams_never_reach_the_new_schedule(sdb, edition):
    sdb.field(OLD, 10)
    new = sdb.field(NEW, 4)
    edition(NEW)
    assert sched.team_count() == 4
    assert {t["id"] for t in sched.seed_map().values()} == set(new)
    assert sched.seeds_locked()
    sched.materialize_matches()
    assert sdb.ids("SELECT team_a_id, team_b_id FROM lan_schedule") == set(new)
    assert len(sched.get_matches()) == sum(len(r) for r in sched.schedule_for(4))
    assert all(m["a_name"].startswith(NEW) and m["b_name"].startswith(NEW) for m in sched.get_matches())


def test_the_past_edition_still_reads_its_own_field(sdb, edition):
    old = sdb.field(OLD, 10)
    sdb.field(NEW, 4)
    edition(OLD)
    assert sched.team_count() == 10
    assert {t["id"] for t in sched.seed_map().values()} == set(old)


def test_seeding_ranks_and_writes_only_this_editions_teams(sdb, edition):
    old = sdb.field(OLD, 10)
    new = sdb.field(NEW, 4, seeded=False)
    edition(NEW)
    for voter in new:
        others = [t for t in new if t != voter]
        seeding.save_ballot(voter, {t: i for i, t in enumerate(others, 1)})
    standing, _, _ = seeding.compute_and_store()
    assert set(standing) == set(new)
    seeds = {r["id"]: r["seed"] for r in sdb.query_all("SELECT id, seed FROM lan_teams")}
    assert sorted(seeds[t] for t in new) == [1, 2, 3, 4]
    assert [seeds[t] for t in old] == list(range(1, 11))


def test_the_bracket_seeds_from_this_editions_standings_only(sdb, edition):
    sdb.field(OLD, 10)
    new = sdb.field(NEW, 4)
    edition(NEW)
    assert bracket.active_count() == 4
    sched.materialize_matches()
    sdb.execute("UPDATE lan_schedule SET status='final', score_a=5, score_b=1, winner_team_id=team_a_id")
    bracket.generate_bracket()
    assert seeding.get_setting("playoff_team_count") == "4"
    assert sdb.ids("SELECT team_a_id, team_b_id FROM lan_bracket") == set(new)


# ── field-size text ────────────────────────────────────────────────────────
def _pages(fake_db, n):
    teams = [{"id": 100 + s, "name": f"Team {s}", "tag": f"T{s}", "seed": s, "players": []}
             for s in range(1, n + 1)]
    (fake_db
     .add("COUNT(*) AS c FROM lan_teams", {"c": n})
     .add("COUNT(*) AS n FROM lan_teams", {"n": n})
     .add("WHERE seed IS NOT NULL", teams)
     .add("FROM lan_players", [])
     .add("FROM lan_teams", teams)
     .add("FROM lan_schedule", [])
     .add("FROM lan_bracket", [])
     .add("FROM lan_settings", None))


def _text(resp):
    assert resp.status_code == 200, resp.text[:400]
    html = resp.text
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


TEN_TEAM_LINES = [
    "ten teams, six rounds",
    "each team plays six of the other nine",
    "seeds 1–6 bye to the Quarterfinals, 7–10 open in the Play-in",
    "Play-in (seeds 7–10) → Quarterfinals (the two play-in winners join seeds 1–6)",
    "play-in losers settle 9th/10th",
]


def test_the_ten_team_rules_still_read_as_before(client, fake_db):
    _pages(fake_db, 10)
    text = _text(client.get("/rules"))
    for line in TEN_TEAM_LINES[2:]:
        assert line in text
    assert "10 teams, 6 rounds" in text
    assert "each team plays 6 of the other 9" in text


@pytest.mark.parametrize("n", [5, 9, 13, 20])
def test_the_rules_and_schedule_explain_the_actual_field(client, fake_db, n):
    _pages(fake_db, n)
    f = bracket.format_facts(n)
    rules = _text(client.get("/rules"))
    schedule = _text(client.get("/schedule"))
    for text in (rules, schedule):
        assert not any(line.lower() in text.lower() for line in TEN_TEAM_LINES)
        assert f"{n} teams, " in text
    # The format explanation lives under Rules, Format; the schedule links to it.
    assert f"{n} teams, {f['rounds']} rounds" in rules
    if f["playin_teams"]:
        assert f"seeds 1–{f['byes']} bye to the {f['first_round']}" in rules
    assert ("top four seeds never meet before Round 4" in rules) == (n >= 9)
    assert "top four seeds never meet" not in schedule


@pytest.mark.parametrize("path", ["/", "/teams"])
def test_the_team_count_has_no_fixed_cap(client, fake_db, path):
    _pages(fake_db, 7)
    text = _text(client.get(path))
    assert "/12" not in text
    assert "12 teams max" not in text


@pytest.mark.parametrize("path", ["/", "/teams"])
def test_a_configured_cap_is_shown(client, fake_db, monkeypatch, path):
    _pages(fake_db, 7)
    monkeypatch.setattr(config, "settings", SimpleNamespace(**{**asdict(config.settings), "team_cap": 16}))
    assert ("7/16" if path == "/" else "7 of 16 places confirmed, 9 left.") in _text(client.get(path))
