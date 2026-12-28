"""A series a later one was drawn from: correcting or undoing it re-seats the
later series, and a re-seated series cannot keep a result its new teams never
played. Run against SQLite so the writes, the resets and the logs are real."""
from types import SimpleNamespace

import pytest

from app import audit, bracket, config, db, veto

from test_edition_isolation import sdb  # noqa: F401  (fixture)

STAFF = 218890328273321984
CAPTAIN = 486227681885683721
T1, T2, T3, T4, T5 = 1, 2, 3, 4, 5

LOGS = """
CREATE TABLE lan_result_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL DEFAULT 'philly-2026', scope TEXT, ref TEXT, action TEXT,
  prev_a INTEGER, prev_b INTEGER, prev_winner INTEGER, prev_status TEXT,
  new_a INTEGER, new_b INTEGER, new_winner INTEGER, new_status TEXT, actor INTEGER);
CREATE TABLE lan_admin_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER, actor_name TEXT, action TEXT,
  target TEXT, old_value TEXT, new_value TEXT);
CREATE TABLE DUAL (x INTEGER);
INSERT INTO DUAL VALUES (1);
"""

LAYOUT = [
    {"key": "QF1", "a": "seed:1", "b": "seed:4"},
    {"key": "QF2", "a": "seed:2", "b": "seed:3"},
    {"key": "SF", "a": "W:QF1", "b": "W:QF2"},
    {"key": "P3", "a": "L:QF1", "b": "L:QF2"},
    {"key": "F", "a": "W:SF", "b": "seed:5"},
]
RANKS = {1: T1, 2: T2, 3: T3, 4: T4, 5: T5}
STAFF_REQ = SimpleNamespace(session={"discord_id": STAFF, "discord_name": "staff"})


@pytest.fixture
def played(sdb, monkeypatch):  # noqa: F811
    """QF1 and QF2 final; SF final from them; F live from SF; P3 vetoed, unplayed."""
    sdb.conn.executescript(LOGS)
    monkeypatch.setattr(bracket, "active_matches", lambda: LAYOUT)
    monkeypatch.setattr(bracket, "active_by_key", lambda: {m["key"]: {"best_of": 3} for m in LAYOUT})
    monkeypatch.setattr(bracket, "_stored_rank_map", lambda: RANKS)
    sdb.txns = []
    real = sdb.execute_all

    def execute_all(stmts):
        stmts = list(stmts)
        sdb.txns.append([s for s, _ in stmts])
        return real(stmts)
    monkeypatch.setattr(db, "execute_all", execute_all)

    def put(key, a, b, sa=None, sb=None, winner=None, status="pending", mapname=None):
        m = next(x for x in LAYOUT if x["key"] == key)
        sdb.execute("INSERT INTO lan_bracket (mkey, source_a, source_b, team_a_id, team_b_id, "
                    "score_a, score_b, winner_team_id, status, map) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (key, m["a"], m["b"], a, b, sa, sb, winner, status, mapname))
    put("QF1", T1, T4, 2, 0, T1, "final")
    put("QF2", T2, T3, 2, 0, T2, "final")
    put("SF", T1, T2, 2, 1, T1, "final")
    put("P3", T4, T3, mapname="dod_anzio")
    put("F", T1, T5, 1, 0, None, "live")
    sdb.execute("INSERT INTO lan_veto (mkey, step_no, actor, action, map) "
                "VALUES ('P3', 0, 'TS', 'ban', 'dod_avalanche')")
    return sdb


def series(sdb, key):
    return sdb.query_one("SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status, map "
                         "FROM lan_bracket WHERE mkey=%s", (key,))


def pending(a, b, mapname=None):
    return {"team_a_id": a, "team_b_id": b, "score_a": None, "score_b": None,
            "winner_team_id": None, "status": "pending", "map": mapname}


def logged(sdb, action):
    return [r["ref"] for r in sdb.query_all(
        "SELECT ref FROM lan_result_audit WHERE action=%s ORDER BY id", (action,))]


def staff_log(sdb, action):
    return [(r["target"], r["old_value"], r["new_value"]) for r in sdb.query_all(
        "SELECT target, old_value, new_value FROM lan_admin_audit WHERE action=%s ORDER BY id",
        (action,))]


def test_a_correction_that_changes_who_advances_resets_everything_it_fed(played):
    bracket.report_series("QF1", 0, 2, actor=STAFF, staff_request=STAFF_REQ)
    assert series(played, "SF") == pending(T4, T2)
    assert series(played, "F") == pending(None, T5)
    assert series(played, "P3") == pending(T1, T3)
    assert played.query_all("SELECT * FROM lan_veto WHERE mkey='P3'") == []
    assert logged(played, "reset") == ["SF", "F"]
    assert staff_log(played, "bracket_reset_upstream") == [
        ("bracket:SF", "2-1", "pending"), ("bracket:F", "1-0", "pending")]
    assert staff_log(played, "bracket_result_after_downstream") == [("bracket:QF1", "2-0", "0-2")]
    # The correction and everything it re-seated commit together.
    first = played.txns[0]
    assert first[0].startswith("UPDATE lan_bracket SET score_a")
    assert any("WHERE mkey=%s" in s and "status='pending'" in s for s in first)


def test_a_score_correction_with_the_same_winner_keeps_what_it_fed(played):
    bracket.report_series("QF1", 2, 1, actor=STAFF, staff_request=STAFF_REQ)
    assert series(played, "SF")["winner_team_id"] == T1
    assert series(played, "F")["score_a"] == 1
    assert series(played, "P3")["map"] == "dod_anzio"
    assert logged(played, "reset") == []


def test_a_forfeit_that_reverses_a_result_resets_what_it_fed(played):
    bracket.record_forfeit("QF1", "b", "forfeit", STAFF_REQ)
    assert series(played, "SF") == pending(T4, T2)
    assert logged(played, "reset") == ["SF", "F"]


def test_undo_of_a_correction_resets_what_the_correction_fed(played):
    bracket.report_series("QF1", 0, 2, actor=STAFF, staff_request=STAFF_REQ)
    played.execute("UPDATE lan_bracket SET score_a=2, score_b=0, winner_team_id=%s, status='final' "
                   "WHERE mkey='SF'", (T4,))
    edit = played.query_one("SELECT id FROM lan_result_audit WHERE ref='QF1' AND action='edit'")["id"]
    audit.undo(edit, STAFF, STAFF_REQ)
    assert series(played, "QF1")["winner_team_id"] == T1
    assert series(played, "SF") == pending(T1, T2)
    assert logged(played, "reset")[-1] == "SF"
    assert staff_log(played, "bracket_result_after_downstream")[-1] == ("bracket:QF1", "0-2", "2-0")


def test_undo_refuses_a_result_from_a_pairing_that_has_since_changed(played):
    played.execute("INSERT INTO lan_result_audit (scope, ref, action, prev_a, prev_b, prev_winner, "
                   "prev_status, new_a, new_b, new_winner, new_status, actor) "
                   "VALUES ('bracket','SF','edit',2,0,%s,'final',2,1,%s,'final',%s)", (T1, T1, STAFF))
    stale = played.query_one("SELECT MAX(id) AS id FROM lan_result_audit")["id"]
    bracket.report_series("QF1", 0, 2, actor=STAFF, staff_request=STAFF_REQ)
    reset = played.query_one("SELECT id FROM lan_result_audit WHERE ref='SF' AND action='reset'")["id"]
    for row in (stale, reset):
        with pytest.raises(ValueError, match="different pairing"):
            audit.undo(row, STAFF, STAFF_REQ)
    assert series(played, "SF") == pending(T4, T2)


def test_a_captain_report_still_reseats_an_unplayed_series(played):
    played.execute("UPDATE lan_bracket SET score_a=NULL, score_b=NULL, winner_team_id=NULL, "
                   "status='pending' WHERE mkey IN ('SF','F')")
    played.execute("INSERT INTO lan_result_audit (edition, scope, ref, action, actor) "
                   "VALUES (%s,'bracket','QF2','report',%s)", (config.edition(), CAPTAIN))
    bracket.report_series("QF2", 0, 2, actor=CAPTAIN)
    assert series(played, "SF") == pending(T1, T3)
    assert logged(played, "reset") == []


def test_plan_settles_in_one_pass_and_is_empty_when_nothing_moved(played):
    rows = {r["mkey"]: r for r in played.query_all("SELECT * FROM lan_bracket")}
    assert bracket.plan_dependents(rows, RANKS, LAYOUT) == {}


# ── generate, veto ──────────────────────────────────────────────────────────
def test_generate_refuses_over_a_reported_result_whichever_route_asks(played):
    for fn in (bracket.generate_bracket, bracket.regenerate_bracket):
        with pytest.raises(ValueError, match="already have reported results"):
            fn(STAFF_REQ)
    assert len(played.query_all("SELECT * FROM lan_bracket")) == len(LAYOUT)


def test_generating_drops_every_veto_log(played, monkeypatch):
    played.execute("UPDATE lan_bracket SET score_a=NULL, score_b=NULL, winner_team_id=NULL, "
                   "status='pending'")
    monkeypatch.setattr(bracket, "_rank_map_from_standings",
                        lambda: ({r: t for r, t in RANKS.items()} | {6: 6}, False))
    bracket.generate_bracket(STAFF_REQ)
    assert played.query_all("SELECT * FROM lan_veto") == []
    assert staff_log(played, "bracket_generate") == [("bracket", None, "6 teams")]
    assert len(played.txns) == 1


def test_a_veto_reset_clears_the_maps_it_chose(played):
    veto.reset("P3", STAFF_REQ)
    assert series(played, "P3")["map"] is None
    assert played.query_all("SELECT * FROM lan_veto") == []
    assert staff_log(played, "veto_reset") == [("bracket:P3", None, None)]
    assert len(played.txns) == 1


def test_a_double_submitted_veto_step_is_refused_not_a_500(played, monkeypatch):
    import pymysql

    def taken(*a, **k):
        raise pymysql.err.IntegrityError(1062, "Duplicate entry for key 'uq_mkey_step'")
    monkeypatch.setattr(veto, "get_state", lambda mkey: {
        "ready": True, "complete": False, "current": {"actor": "TS", "action": "ban"},
        "remaining": ["dod_anzio"], "step_no": 1})
    monkeypatch.setattr(db, "execute", taken)
    with pytest.raises(ValueError, match="already recorded"):
        veto.act("P3", STAFF, "dod_anzio", None)
