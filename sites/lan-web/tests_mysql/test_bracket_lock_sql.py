"""The bracket series lock against real MySQL: the guarded UPDATE reads the
table it writes, which MySQL refuses outright unless the read is materialized,
and a fake db cannot tell the difference."""
import pytest

from app import bracket, db, result_flags
from mysql_helpers import EDITION, STAFF, make_team, one, rows

CAPTAIN = 100000000000000931
REAL_CASCADE, REAL_RESOLVE = bracket.cascade_stmts, bracket.resolve_dependents


@pytest.fixture
def series(monkeypatch):
    """QF1 is final and feeds SF1, which is still pending."""
    monkeypatch.setattr(bracket, "resolve_dependents", lambda: None)
    monkeypatch.setattr(bracket, "cascade_stmts", lambda *a, **k: [])
    db.execute("DELETE FROM lan_bracket")
    db.execute("DELETE FROM lan_result_audit WHERE scope='bracket'")
    a, b, c = make_team("Alpha"), make_team("Bravo"), make_team("Charlie")
    insert = ("INSERT INTO lan_bracket (edition, bracket, mkey, stage, slot, source_a, source_b, "
              "team_a_id, team_b_id, score_a, score_b, winner_team_id, status) "
              "VALUES (%s,'upper',%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s)")
    db.execute(insert, (EDITION, "QF1", "QF", "seed:1", "W:PI2", a, b, 2, 0, a, "final"))
    db.execute(insert, (EDITION, "SF1", "SF", "W:QF1", "W:QF2", a, c, None, None, None, "pending"))
    yield a, b
    db.execute("DELETE FROM lan_bracket")
    db.execute("DELETE FROM lan_result_audit WHERE scope='bracket'")


def qf1():
    return one("SELECT score_a, score_b, winner_team_id, status FROM lan_bracket WHERE mkey='QF1'")


def audit_rows():
    return rows("SELECT action, actor FROM lan_result_audit WHERE scope='bracket' AND ref='QF1'")


def captain_reported_it():
    db.execute("INSERT INTO lan_result_audit (edition, scope, ref, action, new_a, new_b, actor) "
               "VALUES (%s, 'bracket', 'QF1', 'report', 2, 0, %s)", (EDITION, CAPTAIN))


def play_sf1():
    db.execute("UPDATE lan_bracket SET score_a=1, score_b=0, status='live' WHERE mkey='SF1'")


def test_a_captain_changes_a_series_while_what_it_feeds_is_pending(series):
    _, b = series
    captain_reported_it()
    assert not bracket.series_locked("QF1")
    bracket.report_series("QF1", 0, 2, actor=CAPTAIN)
    assert qf1() == {"score_a": 0, "score_b": 2, "winner_team_id": b, "status": "final"}
    assert audit_rows() == [{"action": "report", "actor": CAPTAIN}, {"action": "edit", "actor": CAPTAIN}]


def test_the_other_captain_cannot_change_a_reported_series(series):
    captain_reported_it()
    with pytest.raises(result_flags.AlreadyReported):
        bracket.report_series("QF1", 0, 2, actor=CAPTAIN + 1)
    assert qf1()["score_a"] == 2
    assert audit_rows() == [{"action": "report", "actor": CAPTAIN}]


def test_a_report_that_raced_the_downstream_result_writes_nothing(series, monkeypatch):
    captain_reported_it()
    play_sf1()
    assert bracket.series_locked("QF1")
    monkeypatch.setattr(bracket, "series_locked", lambda mkey: False)
    bracket.report_series("QF1", 0, 2, actor=CAPTAIN)
    assert qf1()["score_a"] == 2
    assert audit_rows() == [{"action": "report", "actor": CAPTAIN}]


def test_staff_correct_a_locked_series_with_both_records(series, staff_request):
    _, b = series
    play_sf1()
    with pytest.raises(bracket.SeriesLocked):
        bracket.report_series("QF1", 0, 2, actor=CAPTAIN)
    bracket.report_series("QF1", 1, 2, actor=STAFF, staff_request=staff_request)
    assert qf1() == {"score_a": 1, "score_b": 2, "winner_team_id": b, "status": "final"}
    assert audit_rows() == [{"action": "edit", "actor": STAFF}]
    assert rows("SELECT target, old_value, new_value FROM lan_admin_audit WHERE action=%s",
                "bracket_result_after_downstream") == [
        {"target": "bracket:QF1", "old_value": "2-0", "new_value": "1-2"}]


def test_a_staff_correction_resets_the_series_it_fed(series, staff_request, monkeypatch):
    a, b = series
    c = one("SELECT team_b_id FROM lan_bracket WHERE mkey='SF1'")["team_b_id"]
    monkeypatch.setattr(bracket, "cascade_stmts", REAL_CASCADE)
    monkeypatch.setattr(bracket, "resolve_dependents", REAL_RESOLVE)
    monkeypatch.setattr(bracket, "active_matches", lambda: [
        {"key": "QF1", "a": "seed:1", "b": "seed:2"}, {"key": "SF1", "a": "W:QF1", "b": "seed:3"}])
    monkeypatch.setattr(bracket, "_stored_rank_map", lambda: {1: a, 2: b, 3: c})
    db.execute("UPDATE lan_bracket SET source_b='seed:2' WHERE mkey='QF1'")
    db.execute("UPDATE lan_bracket SET source_b='seed:3', `map`='dod_anzio' WHERE mkey='SF1'")
    db.execute("DELETE FROM lan_veto WHERE mkey='SF1'")
    db.execute("INSERT INTO lan_veto (edition, mkey, step_no, actor, action, map) "
               "VALUES (%s, 'SF1', 0, 'TS', 'ban', 'dod_avalanche')", (EDITION,))
    play_sf1()
    bracket.report_series("QF1", 0, 2, actor=STAFF, staff_request=staff_request)
    assert one("SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status, `map` "
               "FROM lan_bracket WHERE mkey='SF1'") == {
        "team_a_id": b, "team_b_id": c, "score_a": None, "score_b": None,
        "winner_team_id": None, "status": "pending", "map": None}
    assert rows("SELECT action FROM lan_result_audit WHERE scope='bracket' AND ref='SF1'") == [
        {"action": "reset"}]
    assert rows("SELECT target, old_value FROM lan_admin_audit WHERE action=%s",
                "bracket_reset_upstream") == [{"target": "bracket:SF1", "old_value": "1-0"}]
    assert rows("SELECT id FROM lan_veto WHERE mkey='SF1'") == []
    db.execute("DELETE FROM lan_veto WHERE mkey='SF1'")
