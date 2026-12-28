"""The ages /watch times a late match by, on real MySQL: on_now swallows a failed
read, so a statement MySQL refuses would otherwise go unnoticed."""
from app import admin_audit, db, on_now
from mysql_helpers import EDITION, OTHER_EDITION, STAFF


def test_result_and_call_ages_read_back(client):
    db.execute("DELETE FROM lan_result_audit")
    insert = ("INSERT INTO lan_result_audit (edition, scope, ref, action, new_status, created_at) "
              "VALUES (%s,%s,%s,'report','final', NOW() - INTERVAL %s MINUTE)")
    for ed, scope, ref, ago in ((EDITION, "schedule", "7", 90), (EDITION, "schedule", "7", 10),
                                (EDITION, "bracket", "QF1", 5), (OTHER_EDITION, "schedule", "8", 1)):
        db.execute(insert, (ed, scope, ref, ago))
    try:
        ages = on_now.result_ages()
        assert set(ages) == {("schedule", "7"), ("bracket", "QF1")}
        assert 590 <= ages[("schedule", "7")] <= 660     # the latest entry, in seconds
    finally:
        db.execute("DELETE FROM lan_result_audit")

    admin_audit.log(STAFF, "staff", "schedule_station", "match:7", None, 3)
    admin_audit.log(STAFF, "staff", "schedule_station", "match:9", None, None)   # taken off its server
    admin_audit.log(STAFF, "staff", "bracket_station", "bracket:QF1", None, 2)
    calls = on_now.call_ages()
    assert set(calls) == {("schedule", "7"), ("bracket", "QF1")}
    assert all(0 <= age <= 60 for age in calls.values())
