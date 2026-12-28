"""The event tables carry their edition (migration 0038), so the next event can
be seeded, drawn and bracketed while the last one's archive keeps its rows:
schedule, bracket, veto, result log, stations, streams, award ballots, photos
and demos, and the event-state settings beside them.

Run against SQLite through the app's own db functions, so every statement the
app writes is the one exercised. The MySQL suite runs the same lifecycle
against the real schema."""
import re
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import bracket, config, db, seeding
from app import schedule as sched
from app.main import app
from conftest import sign_in


@pytest.fixture(autouse=True)
def _no_roster_minimum(monkeypatch):
    """These fields are teams without players; the seeding minimum is held in test_roster_window."""
    from app import registration
    monkeypatch.setattr(registration, "min_roster", lambda: 0)

STAFF = 100000000000000901

OLD, NEW = "philly-2026", "philly-2027"
ROOT = Path(__file__).resolve().parents[1]
EVENT_TABLES = ["lan_schedule", "lan_bracket", "lan_veto", "lan_result_audit", "lan_stations",
                "lan_streams", "lan_awards", "lan_photos", "lan_demos"]

SCHEMA = """
CREATE TABLE lan_teams (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, name TEXT NOT NULL,
  tag TEXT, seed INTEGER, checked_in_at TEXT, registered_by INTEGER, approved_at TEXT,
  UNIQUE (edition, name));
CREATE TABLE lan_players (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, team_id INTEGER,
  discord_id INTEGER, discord_name TEXT, display_name TEXT, steam_id TEXT,
  is_captain INTEGER DEFAULT 0, is_sub INTEGER DEFAULT 0, invite_id INTEGER, paid_at TEXT, paid_by INTEGER,
  checked_in_at TEXT);
CREATE TABLE lan_invites (id INTEGER PRIMARY KEY AUTOINCREMENT, accepted_at TEXT);
CREATE TABLE lan_schedule (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, round INTEGER, station INTEGER,
  map TEXT, status TEXT, team_a_id INTEGER, team_b_id INTEGER, score_a INTEGER,
  score_b INTEGER, winner_team_id INTEGER, reported_by INTEGER, reported_at TEXT);
CREATE TABLE lan_bracket (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, bracket TEXT, mkey TEXT,
  stage TEXT, slot INTEGER, source_a TEXT, source_b TEXT, team_a_id INTEGER, team_b_id INTEGER,
  status TEXT, score_a INTEGER, score_b INTEGER, winner_team_id INTEGER, station INTEGER,
  map TEXT, UNIQUE (edition, mkey));
CREATE TABLE lan_veto (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, mkey TEXT, step_no INTEGER,
  actor TEXT, action TEXT, map TEXT, side TEXT, by_discord INTEGER,
  UNIQUE (edition, mkey, step_no));
CREATE TABLE lan_result_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, scope TEXT, ref TEXT,
  action TEXT, prev_a INTEGER, prev_b INTEGER, prev_winner INTEGER, prev_status TEXT,
  new_a INTEGER, new_b INTEGER, new_winner INTEGER, new_status TEXT, actor INTEGER,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE lan_stations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, label TEXT, connect TEXT,
  password TEXT, now_playing TEXT, status TEXT DEFAULT 'idle', sort_order INTEGER DEFAULT 0);
CREATE TABLE lan_streams (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, label TEXT, url TEXT,
  caster TEXT, live INTEGER DEFAULT 0, sort_order INTEGER DEFAULT 0);
CREATE TABLE lan_awards (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, slug TEXT, title TEXT,
  kind TEXT DEFAULT 'player', is_open INTEGER DEFAULT 0, sort_order INTEGER DEFAULT 0,
  UNIQUE (edition, slug));
CREATE TABLE lan_award_votes (
  award_id INTEGER, voter INTEGER, target_id INTEGER, created_at TEXT,
  PRIMARY KEY (award_id, voter));
CREATE TABLE lan_photos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, stored_name TEXT, caption TEXT,
  uploaded_by INTEGER, uploaded_ip TEXT, uploaded_name TEXT,
  uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE lan_demos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, alias TEXT, team_id INTEGER,
  schedule_id INTEGER, bracket_mkey TEXT, category TEXT DEFAULT 'match',
  original_filename TEXT, stored_name TEXT, size_bytes INTEGER, note TEXT, uploaded_by INTEGER,
  uploaded_ip TEXT, uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE lan_seed_ballots (
  voting_team_id INTEGER, ranked_team_id INTEGER, rank_pos INTEGER, submitted_by INTEGER);
CREATE TABLE lan_settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE lan_admins (discord_id INTEGER PRIMARY KEY, label TEXT, added_by INTEGER,
  added_at TEXT);
CREATE TABLE lan_admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER,
  actor_name TEXT, action TEXT, target TEXT, old_value TEXT, new_value TEXT,
  at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def _sqlite(sql: str) -> str:
    return (sql.replace("%s", "?").replace(" FOR UPDATE", "")
            .replace("ON DUPLICATE KEY UPDATE v=VALUES(v)", "ON CONFLICT(k) DO UPDATE SET v=excluded.v"))


def _field(value, *options):
    return options.index(value) + 1 if value in options else 0


class _Cursor:
    def __init__(self, conn):
        self.c = conn.cursor()

    def execute(self, sql, params=None):
        return self.c.execute(_sqlite(sql), tuple(params or ()))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Conn:
    def __init__(self, conn):
        self.conn = conn

    def cursor(self):
        return _Cursor(self.conn)


class LiteDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("FIELD", -1, _field)
        self.conn.executescript(SCHEMA)
        self.statements = []

    def _run(self, sql, params):
        self.statements.append(" ".join(sql.split()))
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
        yield _Conn(self.conn)

    def insert(self, table, **cols):
        names = ", ".join(cols)
        marks = ", ".join("?" * len(cols))
        return self.conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})",
                                 tuple(cols.values())).lastrowid

    def field(self, ed, n):
        return [self.insert("lan_teams", edition=ed, name=f"{ed} team {s}", tag=f"T{s}", seed=s)
                for s in range(1, n + 1)]

    def rows(self, table, ed):
        return [dict(r) for r in self.conn.execute(
            f"SELECT * FROM {table} WHERE edition=? ORDER BY id", (ed,)).fetchall()]

    def snapshot(self, ed):
        out = {t: self.rows(t, ed) for t in EVENT_TABLES}
        out["settings"] = dict(self.conn.execute(
            "SELECT k, v FROM lan_settings WHERE k LIKE ?", (f"%:{ed}",)).fetchall())
        return out


@pytest.fixture
def lite(monkeypatch):
    s = LiteDB()
    for fn in ("query_one", "query_all", "execute", "execute_all", "get_conn"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def running(monkeypatch, tmp_path):
    """Point every loaded app module at one replaced settings value."""
    def use(ed):
        new = replace(config.settings, edition=ed, admin_discord_ids=frozenset({STAFF}),
                      photo_dir=str(tmp_path))
        old = config.settings
        for name, mod in list(sys.modules.items()):
            if (name == "app" or name.startswith("app.")) and getattr(mod, "settings", None) is old:
                monkeypatch.setattr(mod, "settings", new)
        monkeypatch.setattr(config, "settings", new)
    return use


def played_2026(lite, running):
    """A finished 2026 event: drawn, played, bracketed, decided, with everything
    the archive serves filed beside it."""
    running(OLD)
    old = lite.field(OLD, 10)
    sched.materialize_matches()
    lite.conn.execute("UPDATE lan_schedule SET status='final', score_a=5, score_b=1, "
                      "winner_team_id=team_a_id WHERE edition=?", (OLD,))
    bracket.generate_bracket()
    first = lite.rows("lan_bracket", OLD)[0]
    lite.conn.execute("UPDATE lan_bracket SET status='final', score_a=2, score_b=0, "
                      "winner_team_id=team_a_id, map='anzio' WHERE id=?", (first["id"],))
    lite.insert("lan_veto", edition=OLD, mkey=first["mkey"], step_no=0, actor="TS",
                action="ban", map="harrington")
    lite.insert("lan_result_audit", edition=OLD, scope="bracket", ref=first["mkey"],
                action="report", new_a=2, new_b=0, new_status="final")
    lite.insert("lan_stations", edition=OLD, label="Server 1", connect="1.2.3.4:27015")
    lite.insert("lan_streams", edition=OLD, label="Main stage", url="https://twitch.tv/x")
    aw = lite.insert("lan_awards", edition=OLD, slug="mvp", title="MVP", is_open=0)
    p = lite.insert("lan_players", edition=OLD, team_id=old[0], discord_id=7,
                    display_name="oldtimer")
    lite.insert("lan_award_votes", award_id=aw, voter=7, target_id=p)
    lite.insert("lan_photos", edition=OLD, stored_name="000001.jpg", caption="2026 crowd",
                uploaded_by=7)
    lite.insert("lan_demos", edition=OLD, alias="oldtimer", team_id=old[0],
                bracket_mkey=first["mkey"], original_filename="a.dem", stored_name="000001.zip",
                size_bytes=10)
    for flag in ("seeding_results_published", "map_skip_results_published",
                 "schedule_sat_published", "schedule_sun_published"):
        seeding.set_setting(seeding.flag_key(flag), "1")
    seeding.set_setting("final_placements", "[1,2,3]")
    return old


# ── generating 2027 leaves 2026 alone ─────────────────────────────────────
def test_drawing_and_bracketing_2027_leaves_every_2026_row_intact(lite, running):
    played_2026(lite, running)
    before = lite.snapshot(OLD)
    assert all(before[t] for t in EVENT_TABLES), "the 2026 fixture must fill every table"

    running(NEW)
    new = lite.field(NEW, 4)
    sched.materialize_matches()
    lite.conn.execute("UPDATE lan_schedule SET status='final', score_a=3, score_b=1, "
                      "winner_team_id=team_a_id WHERE edition=?", (NEW,))
    bracket.generate_bracket()
    sched.set_round_map(1, "thunder2")
    first = lite.rows("lan_bracket", NEW)[0]
    bracket.set_station(first["mkey"], 3)
    bracket.set_map(first["mkey"], "anzio")

    assert lite.snapshot(OLD) == before
    assert {r["team_a_id"] for r in lite.rows("lan_schedule", NEW)} <= set(new)
    assert lite.rows("lan_bracket", NEW)


def test_2026_results_no_longer_block_drawing_2027(lite, running):
    played_2026(lite, running)
    running(NEW)
    lite.field(NEW, 4)
    sched.materialize_matches()   # refused while any row in the whole table had a result
    assert len(lite.rows("lan_schedule", NEW)) == sum(len(r) for r in sched.schedule_for(4))


def test_regenerating_2027_still_refuses_once_2027_has_a_result(lite, running):
    running(NEW)
    lite.field(NEW, 4)
    sched.materialize_matches()
    lite.conn.execute("UPDATE lan_schedule SET status='final', score_a=1, score_b=0 "
                      "WHERE id=(SELECT MIN(id) FROM lan_schedule)")
    with pytest.raises(ValueError, match="already have reported results"):
        sched.materialize_matches()


def test_a_2026_bracket_does_not_lock_2027_group_results(lite, running):
    played_2026(lite, running)
    running(NEW)
    lite.field(NEW, 4)
    sched.materialize_matches()
    assert not sched.results_locked()


def test_a_2026_match_cannot_be_reported_while_2027_runs(lite, running):
    played_2026(lite, running)
    old_match = lite.rows("lan_schedule", OLD)[0]
    running(NEW)
    with pytest.raises(ValueError, match="No such match"):
        sched.report_result(old_match["id"], 9, 0, 1)
    with pytest.raises(ValueError, match="No such bracket match"):
        bracket.report_series(lite.rows("lan_bracket", OLD)[1]["mkey"], 2, 0)


def test_the_running_editions_reads_see_only_its_own_rows(lite, running):
    played_2026(lite, running)
    running(NEW)
    assert sched.get_matches() == [] and bracket.get_bracket() == []
    assert not sched.matches_exist() and not bracket.bracket_exists()
    assert sched.get_matches(OLD) and bracket.get_bracket(OLD)


# ── the event-state settings ──────────────────────────────────────────────
@pytest.mark.parametrize("flag", ["seeding_results_published", "map_skip_results_published",
                                  "schedule_sat_published", "schedule_sun_published"])
def test_each_publish_switch_is_per_edition(lite, running, flag):
    played_2026(lite, running)
    running(NEW)
    assert seeding.flag_key(flag) == f"{flag}:{NEW}"
    assert not seeding.is_published(flag)
    assert seeding.is_published(flag, OLD)
    seeding.set_setting(seeding.flag_key(flag), "1")
    assert seeding.is_published(flag)
    seeding.set_setting(seeding.flag_key(flag), "0")
    assert seeding.is_published(flag, OLD)


def test_a_new_edition_inherits_no_placements_or_frozen_bracket(lite, running):
    played_2026(lite, running)
    running(NEW)
    for key in ("final_placements", "playoff_seeds", "playoff_team_count", "poll_open"):
        assert seeding.get_setting(key) is None, key
    assert seeding.get_setting("final_placements", ed=OLD) == "[1,2,3]"


def test_site_wide_settings_stay_bare(lite, running):
    running(NEW)
    for key in ("announcement", "preview_banner", "twitch_channel"):
        assert seeding.setting_key(key) == key


def test_a_key_that_already_names_an_edition_is_left_alone():
    assert seeding.setting_key(f"checkin_open:{OLD}") == f"checkin_open:{OLD}"
    assert seeding.setting_key(f"stats_published:{OLD}") == f"stats_published:{OLD}"
    assert seeding.flag_key("stats_published", OLD) == f"stats_published:{OLD}"


# ── the public API keeps answering for 2026 ───────────────────────────────
def test_the_2026_archive_apis_still_return_2026_while_2027_runs(lite, running):
    played_2026(lite, running)
    running(NEW)
    lite.insert("lan_photos", edition=NEW, stored_name="000002.jpg", caption="2027 crowd")
    c = TestClient(app)

    photos = c.get(f"/api/photos?edition={OLD}").json()
    assert [p["caption"] for p in photos] == ["2026 crowd"]
    assert [p["caption"] for p in c.get("/api/photos").json()] == ["2027 crowd"]

    demos = c.get(f"/api/demos?edition={OLD}").json()
    assert [d["alias"] for d in demos] == ["oldtimer"]
    assert demos[0]["match_label"]          # labelled from 2026's own bracket
    assert c.get("/api/demos").json() == []

    awards = c.get(f"/api/awards?edition={OLD}").json()
    assert [a["slug"] for a in awards["awards"]] == ["mvp"]
    assert awards["awards"][0]["results"] == [{"label": "oldtimer", "votes": 1}]
    assert awards["can_vote"] is False and awards["players"] == []
    assert c.get("/api/awards").json()["awards"] == []


def test_without_a_named_edition_the_apis_answer_for_the_running_one(lite, running):
    played_2026(lite, running)
    c = TestClient(app)
    assert [p["caption"] for p in c.get("/api/photos").json()] == ["2026 crowd"]


@pytest.mark.parametrize("bad", ["../x", "PHILLY", "a b", "x" * 40, "-lead"])
def test_a_malformed_edition_is_a_400(lite, running, bad):
    running(NEW)
    c = TestClient(app)
    for path in ("/api/photos", "/api/demos", "/api/awards"):
        assert c.get(path, params={"edition": bad}).status_code == 400, path


def test_a_photo_from_the_archive_is_still_served_and_can_still_be_taken_down(
        lite, running, tmp_path):
    """A takedown request must outlive the event the photo came from."""
    played_2026(lite, running)
    running(NEW)
    (tmp_path / "000001.jpg").write_bytes(b"\xff\xd8\xff")
    pid = lite.rows("lan_photos", OLD)[0]["id"]
    c = TestClient(app)
    assert c.get(f"/gallery/{pid}/img").status_code == 200
    sign_in(c, STAFF, "staff")
    r = c.post("/admin/gallery/delete", data={"photo_id": pid}, follow_redirects=False)
    assert r.status_code == 303
    assert lite.rows("lan_photos", OLD) == []
    assert not (tmp_path / "000001.jpg").exists()


# ── the code holds no unscoped wipe ───────────────────────────────────────
_WIPE = re.compile(r"DELETE FROM (lan_(?:schedule|bracket|veto|result_audit|stations|streams|"
                   r"awards|photos|demos))\b([^\"']*)")


def test_no_event_table_is_ever_deleted_without_a_where():
    found = []
    for path in list((ROOT / "app").rglob("*.py")) + list((ROOT / "tools").glob("*.py")):
        for m in _WIPE.finditer(path.read_text(encoding="utf-8")):
            if "WHERE" not in m.group(2):
                found.append(f"{path.relative_to(ROOT)}: DELETE FROM {m.group(1)}{m.group(2)}")
    assert found == []


@pytest.mark.parametrize("table", ["lan_schedule", "lan_bracket", "lan_veto"])
def test_generating_deletes_only_the_running_editions_rows(lite, running, table):
    played_2026(lite, running)
    running(NEW)
    lite.field(NEW, 4)
    lite.statements.clear()
    sched.materialize_matches()
    lite.conn.execute("UPDATE lan_schedule SET status='final', score_a=3, score_b=1, "
                      "winner_team_id=team_a_id WHERE edition=?", (NEW,))
    bracket.generate_bracket()
    deletes = [s for s in lite.statements if s.startswith(f"DELETE FROM {table}")]
    assert deletes and all(s.endswith("WHERE edition=%s") for s in deletes), deletes


# ── staff status ──────────────────────────────────────────────────────────
def test_admin_status_rows_describe_the_running_edition(lite, running):
    played_2026(lite, running)
    running(NEW)
    lite.field(NEW, 4)
    c = TestClient(app)
    sign_in(c, STAFF, "staff")
    html = c.get("/admin").text
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "Group stage · not generated" in text
    assert "Playoff bracket · not generated" in text
    assert "PUBLIC" not in text
    assert "Staff: Philly 2027" in text


# ── the migration ─────────────────────────────────────────────────────────
def _migration():
    from migrate import split_statements
    sql = (ROOT / "migrations" / "0038_event_tables_per_edition.sql").read_text(encoding="utf-8")
    return [" ".join(s.split()) for s in split_statements(sql)]


def test_the_migration_is_the_next_number():
    names = sorted(p.name for p in (ROOT / "migrations").glob("*.sql"))
    at = names.index("0038_event_tables_per_edition.sql")
    assert names[at - 1].startswith("0037_")
    assert all(not n.startswith("0038_") for n in names[at + 1:])


@pytest.mark.parametrize("table", EVENT_TABLES)
def test_every_event_table_backfills_to_2026_and_then_loses_the_default(table):
    stmts = _migration()
    add = [s for s in stmts if s.startswith(f"ALTER TABLE {table} ADD COLUMN edition")]
    drop = [s for s in stmts if s == f"ALTER TABLE {table} ALTER COLUMN edition DROP DEFAULT"]
    assert len(add) == 1 and len(drop) == 1
    assert "VARCHAR(32) NOT NULL DEFAULT 'philly-2026'" in add[0]
    assert stmts.index(add[0]) < stmts.index(drop[0])


def test_the_migration_deletes_and_rewrites_nothing():
    for s in _migration():
        up = s.upper()
        assert not up.startswith(("DELETE", "UPDATE", "TRUNCATE", "DROP TABLE"))
        assert "DROP COLUMN" not in up


def test_the_settings_are_copied_onto_2026_only_and_the_old_rows_kept():
    [ins] = [s for s in _migration() if s.startswith("INSERT")]
    assert ins.startswith("INSERT IGNORE INTO lan_settings")
    assert "CONCAT(s.k, ':philly-2026')" in ins
    assert "2027" not in ins and "lan_teams" not in ins
    copied = set(re.findall(r"'([a-z_]+)'", ins.split(" IN ", 1)[1]))
    # stats and awards were split by 0029 and 0035; copying them again would be dead weight.
    assert copied == {"seeding_results_published", "map_skip_results_published",
                      "schedule_sat_published", "schedule_sun_published"} | seeding.EDITION_SETTINGS


def test_the_unique_keys_every_edition_reuses_now_include_it():
    flat = " ".join(_migration())
    for old, new in (("uq_bracket_mkey", "uq_bracket_edition_mkey (edition, mkey)"),
                     ("uq_mkey_step", "uq_veto_edition_mkey_step (edition, mkey, step_no)"),
                     ("uq_award_slug", "uq_awards_edition_slug (edition, slug)")):
        assert f"DROP INDEX {old}" in flat and f"ADD UNIQUE KEY {new}" in flat
