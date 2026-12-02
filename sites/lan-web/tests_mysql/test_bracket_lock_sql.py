"""The bracket series lock against real MySQL: the guarded UPDATE reads the
table it writes, which MySQL refuses outright unless the read is materialized,
and a fake db cannot tell the difference."""
import pytest

from app import bracket, db
from mysql_helpers import STAFF, make_team, one, rows

CAPTAIN = 100000000000000931


@pytest.fixture
def series(monkeypatch):
    """QF1 is final and feeds SF1, which is still pending."""
    monkeypatch.setattr(bracket, "resolve_dependents", lambda: None)
    db.execute("DELETE FROM lan_bracket")
    db.execute("DELETE FROM lan_result_audit WHERE scope='bracket'")
    a, b, c = make_team("Alpha"), make_team("Bravo"), make_team("Charlie")
    insert = ("INSERT INTO lan_bracket (bracket, mkey, stage, slot, source_a, source_b, team_a_id, "
              "team_b_id, score_a, score_b, winner_team_id, status) "
              "VALUES ('upper',%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s)")
    db.execute(insert, ("QF1", "QF", "seed:1", "W:PI2", a, b, 2, 0, a, "final"))
    db.execute(insert, ("SF1", "SF", "W:QF1", "W:QF2", a, c, None, None, None, "pending"))
    yield a, b
    db.execute("DELETE FROM lan_bracket")
    db.execute("DELETE FROM lan_result_audit WHERE scope='bracket'")


def qf1():
    return one("SELECT score_a, score_b, winner_team_id, status FROM lan_bracket WHERE mkey='QF1'")


def audit_rows():
    return rows("SELECT action, actor FROM lan_result_audit WHERE scope='bracket' AND ref='QF1'")


def play_sf1():
    db.execute("UPDATE lan_bracket SET score_a=1, score_b=0, status='live' WHERE mkey='SF1'")


def test_a_captain_changes_a_series_while_what_it_feeds_is_pending(series):
    _, b = series
    assert not bracket.series_locked("QF1")
    bracket.report_series("QF1", 0, 2, actor=CAPTAIN)
    assert qf1() == {"score_a": 0, "score_b": 2, "winner_team_id": b, "status": "final"}
    assert audit_rows() == [{"action": "edit", "actor": CAPTAIN}]


def test_a_report_that_raced_the_downstream_result_writes_nothing(series, monkeypatch):
    play_sf1()
    assert bracket.series_locked("QF1")
    monkeypatch.setattr(bracket, "series_locked", lambda mkey: False)
    bracket.report_series("QF1", 0, 2, actor=CAPTAIN)
    assert qf1()["score_a"] == 2
    assert audit_rows() == []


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
