"""0038 against real MySQL: every event table carries an edition with no
default, a backfill gives existing rows philly-2026 and touches nothing else,
and a second edition can be drawn and bracketed beside a finished one without
a single row of the first changing."""
import re
import sys
from dataclasses import replace
from pathlib import Path

import pymysql
import pytest

from app import bracket, config, db, seeding
from app import schedule as sched
from migrate import split_statements
from mysql_helpers import EDITION, OTHER_EDITION, make_team, one, rows

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "0038_event_tables_per_edition.sql"
TABLES = ["lan_schedule", "lan_bracket", "lan_veto", "lan_result_audit", "lan_stations",
          "lan_streams", "lan_awards", "lan_photos", "lan_demos"]
# Children first, so no foreign key trips; the conftest then empties lan_teams.
WIPE = ["lan_veto", "lan_result_audit", "lan_bracket", "lan_schedule", "lan_stations",
        "lan_streams", "lan_award_votes", "lan_awards", "lan_demos", "lan_photos",
        "lan_seed_ballots"]
# The unique keys 0038 replaces, as they stood before it.
OLD_UNIQUE = {"uq_bracket_mkey": "(mkey)", "uq_mkey_step": "(mkey, step_no)",
              "uq_award_slug": "(slug)"}
EDITION_KEYS = ["seeding_results_published", "map_skip_results_published",
                "schedule_sat_published", "schedule_sun_published", "poll_open",
                "map_skip_poll_open", "skip_map", "active_draw", "playoff_seeds",
                "playoff_team_count", "final_placements"]
# The fewest columns each table needs for a row.
MINIMAL = {
    "lan_schedule": {"round": 1, "team_a_id": 1, "team_b_id": 2},
    "lan_bracket": {"bracket": "upper", "stage": "QF", "slot": 1, "mkey": "QF1"},
    "lan_veto": {"mkey": "QF1", "step_no": 0, "actor": "TS", "action": "ban"},
    "lan_result_audit": {"scope": "bracket", "ref": "QF1"},
    "lan_stations": {"label": "Server 1"},
    "lan_streams": {"label": "Main", "url": "https://example.invalid/"},
    "lan_awards": {"slug": "mvp", "title": "MVP"},
    "lan_photos": {"stored_name": "000001.jpg"},
    "lan_demos": {"alias": "a", "original_filename": "a.dem"},
}


def _wipe():
    with db.get_conn() as conn, conn.cursor() as cur:
        for t in WIPE:
            cur.execute(f"DELETE FROM {t}")
        keys = [f"{k}:{ed}" for k in EDITION_KEYS for ed in (EDITION, OTHER_EDITION)]
        cur.execute("DELETE FROM lan_settings WHERE k IN (" + ",".join(["%s"] * len(keys)) + ")",
                    keys)


@pytest.fixture(autouse=True)
def event_tables():
    _wipe()
    yield
    _wipe()


def _run_as(monkeypatch, ed):
    """Every loaded app module reads the same replaced settings value."""
    old = config.settings
    # These fields are teams with no players; the seeding minimum is held in tests/.
    new = replace(old, edition=ed, min_roster=0)
    for name, mod in list(sys.modules.items()):
        if (name == "app" or name.startswith("app.")) and getattr(mod, "settings", None) is old:
            monkeypatch.setattr(mod, "settings", new)


def _statements():
    """One line each, so a statement can be matched by how it starts."""
    return [" ".join(s.split()) for s in split_statements(MIGRATION.read_text(encoding="utf-8"))]


def _insert(table, cols):
    names = ", ".join(f"`{c}`" for c in cols)
    marks = ", ".join(["%s"] * len(cols))
    return db.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(cols.values()))


def _snapshot(ed):
    out = {t: rows(f"SELECT * FROM {t} WHERE edition=%s ORDER BY id", ed) for t in TABLES}
    keys = [f"{k}:{ed}" for k in EDITION_KEYS]
    out["settings"] = rows("SELECT k, v FROM lan_settings WHERE k IN ("
                           + ",".join(["%s"] * len(keys)) + ") ORDER BY k", *keys)
    return out


def _field(ed, n):
    ids = [make_team(f"{ed} {s}", edition=ed) for s in range(1, n + 1)]
    for s, tid in enumerate(ids, 1):
        db.execute("UPDATE lan_teams SET seed=%s WHERE id=%s", (s, tid))
    return ids


def _a_win(mkey):
    """A valid winning score for this series, whatever its best-of."""
    return bracket.wins_for(bracket.active_by_key()[mkey]["best_of"]), 0


def _play_group(ed):
    db.execute("UPDATE lan_schedule SET status='final', score_a=5, score_b=1, "
               "winner_team_id=team_a_id WHERE edition=%s", (ed,))


# ── the schema ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("table", TABLES)
def test_every_event_table_has_an_edition_with_no_default(table):
    col = one("SELECT IS_NULLABLE AS n, COLUMN_DEFAULT AS d FROM information_schema.COLUMNS "
              "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND COLUMN_NAME='edition'", table)
    assert col == {"n": "NO", "d": None}


NO_DEFAULT_FOR_FIELD = 1364


def _refused_for_no_edition(table, cols):
    with pytest.raises(pymysql.err.MySQLError) as e:
        _insert(table, cols)
    assert e.value.args[0] == NO_DEFAULT_FOR_FIELD, e.value.args


@pytest.mark.parametrize("table", TABLES)
def test_a_writer_that_forgets_the_edition_fails(table):
    cols = dict(MINIMAL[table])
    if table == "lan_schedule":
        cols.update(team_a_id=make_team("A"), team_b_id=make_team("B"))
    _refused_for_no_edition(table, cols)


@pytest.mark.parametrize("table,cols", [
    ("lan_bracket", {"bracket": "upper", "stage": "QF", "slot": 1, "mkey": "QF1"}),
    ("lan_veto", {"mkey": "QF1", "step_no": 0, "actor": "TS", "action": "ban"}),
    ("lan_awards", {"slug": "mvp", "title": "MVP"}),
])
def test_a_key_every_edition_reuses_is_unique_within_one_edition_only(table, cols):
    _insert(table, {"edition": OTHER_EDITION, **cols})
    _insert(table, {"edition": EDITION, **cols})
    with pytest.raises(pymysql.err.IntegrityError):
        _insert(table, {"edition": EDITION, **cols})


# ── the backfill, on a copy shaped as before 0038 ──────────────────────────
def _pre_0038_copy(table, stmts):
    """pre_<table>: this table's columns and keys as they were before 0038."""
    pre = f"pre_{table}"
    mine = " ".join(s for s in stmts if s.startswith(f"ALTER TABLE {table} "))
    added = re.findall(r"ADD (?:UNIQUE )?KEY (\w+)", mine)
    dropped = re.findall(r"DROP INDEX (\w+)", mine)
    assert set(dropped) <= set(OLD_UNIQUE), dropped
    undo = [f"DROP INDEX {k}" for k in added] + ["DROP COLUMN edition"]
    undo += [f"ADD UNIQUE KEY {k} {OLD_UNIQUE[k]}" for k in dropped]
    db.execute(f"DROP TABLE IF EXISTS {pre}")
    db.execute(f"CREATE TABLE {pre} LIKE {table}")
    db.execute(f"ALTER TABLE {pre} " + ", ".join(undo))
    return pre


@pytest.mark.parametrize("table", TABLES)
def test_existing_rows_backfill_as_2026_and_nothing_else_changes(table):
    stmts = _statements()
    pre = _pre_0038_copy(table, stmts)
    try:
        rid = _insert(pre, MINIMAL[table])
        before = one(f"SELECT * FROM {pre} WHERE id=%s", rid)
        mine = [s for s in stmts if s.startswith(f"ALTER TABLE {table} ")]
        assert len(mine) == 2
        with db.get_conn() as conn, conn.cursor() as cur:
            for s in mine:
                cur.execute(s.replace(f"ALTER TABLE {table} ", f"ALTER TABLE {pre} ", 1))
        after = one(f"SELECT * FROM {pre} WHERE id=%s", rid)
        assert after.pop("edition") == "philly-2026"
        assert after == before
        assert one(f"SELECT COUNT(*) AS c FROM {pre}")["c"] == 1
        _refused_for_no_edition(pre, MINIMAL[table])
    finally:
        db.execute(f"DROP TABLE IF EXISTS {pre}")


def test_the_settings_copy_onto_2026_keeps_the_old_rows_and_an_existing_one():
    [ins] = [s for s in _statements() if s.startswith("INSERT")]
    keys = EDITION_KEYS + [f"{k}:philly-2026" for k in EDITION_KEYS]
    marks = ",".join(["%s"] * len(keys))
    saved = rows(f"SELECT k, v FROM lan_settings WHERE k IN ({marks})", *keys)
    db.execute(f"DELETE FROM lan_settings WHERE k IN ({marks})", tuple(keys))
    try:
        for k in EDITION_KEYS:
            db.execute("INSERT INTO lan_settings (k, v) VALUES (%s, %s)", (k, f"was-{k}"))
        db.execute("INSERT INTO lan_settings (k, v) VALUES ('poll_open:philly-2026', 'kept')")
        db.execute(ins)
        db.execute(ins)
        got = {r["k"]: r["v"] for r in rows(f"SELECT k, v FROM lan_settings WHERE k IN ({marks})",
                                            *keys)}
        for k in EDITION_KEYS:
            assert got[k] == f"was-{k}"
            assert got[f"{k}:philly-2026"] == ("kept" if k == "poll_open" else f"was-{k}")
        assert not rows("SELECT k FROM lan_settings WHERE k LIKE %s", f"%:{EDITION}")
    finally:
        db.execute(f"DELETE FROM lan_settings WHERE k IN ({marks})", tuple(keys))
        for r in saved:
            db.execute("INSERT INTO lan_settings (k, v) VALUES (%s, %s)", (r["k"], r["v"]))


# ── the next event beside the last one, through the app's own SQL ───────────
def test_drawing_reporting_and_bracketing_2027_leaves_2026_untouched(monkeypatch):
    _run_as(monkeypatch, OTHER_EDITION)
    _field(OTHER_EDITION, 10)
    sched.materialize_matches()
    _play_group(OTHER_EDITION)
    bracket.generate_bracket()
    first = rows("SELECT mkey FROM lan_bracket WHERE edition=%s AND team_a_id IS NOT NULL "
                 "AND team_b_id IS NOT NULL ORDER BY id LIMIT 1", OTHER_EDITION)[0]["mkey"]
    bracket.report_series(first, *_a_win(first), actor=1)
    seeding.set_setting(seeding.flag_key("schedule_sat_published"), "1")
    seeding.set_setting("final_placements", "[1]")
    _insert("lan_photos", {"edition": OTHER_EDITION, "stored_name": "000001.jpg"})
    _insert("lan_demos", {"edition": OTHER_EDITION, "alias": "a", "original_filename": "a.dem",
                          "stored_name": "000001.zip", "bracket_mkey": first})
    _insert("lan_stations", {"edition": OTHER_EDITION, "label": "Server 1"})
    _insert("lan_streams", {"edition": OTHER_EDITION, "label": "Main",
                            "url": "https://example.invalid/"})
    _insert("lan_awards", {"edition": OTHER_EDITION, "slug": "mvp", "title": "MVP"})
    _insert("lan_veto", {"edition": OTHER_EDITION, "mkey": first, "step_no": 0,
                         "actor": "TS", "action": "ban"})
    before = _snapshot(OTHER_EDITION)
    assert all(before[t] for t in TABLES)

    _run_as(monkeypatch, EDITION)
    _field(EDITION, 4)
    sched.materialize_matches()
    match = rows("SELECT id FROM lan_schedule WHERE edition=%s ORDER BY id LIMIT 1", EDITION)[0]
    sched.report_result(match["id"], 3, 1, 1)
    _play_group(EDITION)
    sched.set_round_map(1, "anzio")
    bracket.generate_bracket()
    mkey = rows("SELECT mkey FROM lan_bracket WHERE edition=%s AND team_a_id IS NOT NULL "
                "AND team_b_id IS NOT NULL ORDER BY id LIMIT 1", EDITION)[0]["mkey"]
    bracket.report_series(mkey, *_a_win(mkey), actor=1)
    bracket.set_station(mkey, 2)

    assert _snapshot(OTHER_EDITION) == before
    assert rows("SELECT id FROM lan_bracket WHERE edition=%s", EDITION)
    assert not seeding.is_published("schedule_sat_published")
    assert seeding.get_setting("final_placements") is None


def test_the_seeding_minimum_counts_each_teams_own_players(monkeypatch):
    from app import event_field, registration
    from mysql_helpers import make_player
    _run_as(monkeypatch, EDITION)
    monkeypatch.setattr(registration, "min_roster", lambda: 2)
    full, short = make_team(f"{EDITION} full"), make_team(f"{EDITION} short")
    make_player(full, "a", "STEAM_0:0:901", 901)
    make_player(full, "b", "STEAM_0:0:902", 902)
    make_player(short, "c", "STEAM_0:0:903", 903)
    cond, params = event_field.seedable()
    assert [r["id"] for r in rows(f"SELECT id FROM lan_teams WHERE {cond}", *params)] == [full]
    assert sched.team_count(scheduled=False) == 1
