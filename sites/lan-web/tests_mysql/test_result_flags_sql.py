"""Result flags against real MySQL: the flag row 0034 holds, the guarded log
row on resolve, and a second resolve that writes nothing."""
import pytest

from app import db
from mysql_helpers import EDITION, STAFF, make_player, make_team, one, rows, sign_in

CAP_A, CAP_B = 100000000000000801, 100000000000000802


@pytest.fixture
def played():
    def wipe():
        for t in ("lan_result_flags", "lan_result_audit", "lan_schedule"):
            db.execute(f"DELETE FROM {t}")
    wipe()
    a, b = make_team("Alpha"), make_team("Bravo")
    for tid, did, steam in ((a, CAP_A, "STEAM_0:1:801"), (b, CAP_B, "STEAM_0:1:802")):
        pid = make_player(tid, f"cap{did % 10}", steam, did)
        db.execute("UPDATE lan_players SET is_captain=1 WHERE id=%s", (pid,))
    mid = db.execute(
        "INSERT INTO lan_schedule (edition, round, team_a_id, team_b_id, score_a, score_b, "
        "winner_team_id, status, reported_by) VALUES (%s,1,%s,%s,100,90,%s,'final',%s)",
        (EDITION, a, b, a, CAP_A))
    db.execute("INSERT INTO lan_result_audit (edition, scope, ref, action, new_a, new_b, new_status, "
               "actor) VALUES (%s,'schedule',%s,'report',100,90,'final',%s)",
               (EDITION, str(mid), CAP_A))
    yield {"match": mid, "a": a, "b": b}
    wipe()


def test_a_flag_is_stored_logged_and_resolved_once(client, played):
    sign_in(client, CAP_B, "bcap")
    r = client.post("/result/flag", follow_redirects=False,
                    data={"scope": "schedule", "ref": str(played["match"]), "note": "it was 90-100"})
    assert r.status_code == 303
    flag = one("SELECT * FROM lan_result_flags")
    assert (flag["edition"], flag["team_id"], flag["flagged_by"]) == (EDITION, played["b"], CAP_B)
    assert (flag["score_a"], flag["score_b"], flag["note"], flag["resolved_at"]) == (100, 90, "it was 90-100", None)
    assert one("SELECT score_a, score_b FROM lan_schedule") == {"score_a": 100, "score_b": 90}
    # the same captain again is not a second flag
    client.post("/result/flag", follow_redirects=False,
                data={"scope": "schedule", "ref": str(played["match"]), "note": "again"})
    assert len(rows("SELECT id FROM lan_result_flags")) == 1
    assert one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='result_flag'")["c"] == 1

    sign_in(client, STAFF, "staff")
    for _ in range(2):
        assert client.post("/admin/result-flag/resolve", data={"flag_id": str(flag["id"])},
                           follow_redirects=False).status_code == 303
    done = one("SELECT resolved_at, resolved_by FROM lan_result_flags")
    assert done["resolved_at"] is not None and done["resolved_by"] == STAFF
    assert one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='result_flag_resolve'")["c"] == 1


def test_the_reporter_cannot_flag_their_own_result(client, played):
    sign_in(client, CAP_A, "acap")
    r = client.post("/result/flag", follow_redirects=False,
                    data={"scope": "schedule", "ref": str(played["match"])})
    assert r.status_code == 400 and rows("SELECT id FROM lan_result_flags") == []
