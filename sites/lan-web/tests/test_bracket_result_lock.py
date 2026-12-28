"""A bracket series' result locks once a series it feeds has a result.

The later series was drawn from that result, so a captain changing it would
re-seat a series already being played. Staff can still correct one, and that
correction is logged as a staff action."""
from pathlib import Path

import pytest

from app import bracket, config
from conftest import sign_in

STAFF = 218890328273321984
CAPTAIN = 486227681885683721
TEAM_A, TEAM_B = 10, 20
FED_BY_QF1 = ("W:QF1", "L:QF1", "W:QF1", "L:QF1")


def fed():
    return (config.edition(), *FED_BY_QF1)


@pytest.fixture
def board(fake_db, monkeypatch):
    fake_db.admins = []
    fake_db.downstream_played = False
    fake_db.series = {"team_a_id": TEAM_A, "team_b_id": TEAM_B, "score_a": 2, "score_b": 0,
                      "winner_team_id": TEAM_A, "status": "final"}
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                lambda p: {"player_id": 1, "discord_id": CAPTAIN, "discord_name": "cap",
                           "display_name": "cap", "steam_id": "STEAM_0:0:1", "is_captain": 1,
                           "team_id": TEAM_A, "team_name": "A", "team_tag": "A", "seed": 1}
                if p[0] == CAPTAIN else None)
    fake_db.add("SELECT actor FROM lan_result_audit", {"actor": CAPTAIN})
    fake_db.add("FROM lan_bracket WHERE mkey=%s", lambda p: dict(fake_db.series))

    def downstream(p):
        assert p == fed()
        return {"x": 1} if fake_db.downstream_played else None
    fake_db.add("FROM lan_bracket WHERE edition=%s AND (source_a IN", downstream)
    monkeypatch.setattr(bracket, "active_by_key", lambda: {"QF1": {"best_of": 3}})
    monkeypatch.setattr(bracket, "resolve_dependents", lambda: None)
    monkeypatch.setattr(bracket, "cascade_stmts", lambda *a, **k: [])
    monkeypatch.setattr(bracket, "_lost", lambda *a: [])
    return fake_db


def as_staff(board, client):
    board.admins = [{"discord_id": STAFF, "label": "staff"}]
    sign_in(client, STAFF)


def post(client, a=2, b=1):
    return client.post("/bracket/report", data={"mkey": "QF1", "score_a": str(a),
                                                "score_b": str(b)}, follow_redirects=False)


def writes(board, prefix):
    return [(sql, p) for sql, p in board.writes if sql.startswith(prefix)]


def test_a_captain_can_change_a_series_before_anything_it_feeds_is_played(client, board):
    sign_in(client, CAPTAIN)
    assert post(client, 1, 2).status_code == 303
    (sql, params), = writes(board, "UPDATE lan_bracket")
    assert params[:4] == (1, 2, TEAM_B, "final")
    assert params[4:] == ("QF1", config.edition(), 2, 0, "final", *fed())
    assert "NOT EXISTS" in sql
    (audit_sql, audit_params), = writes(board, "INSERT INTO lan_result_audit")
    assert "NOT EXISTS" in audit_sql and audit_params[-5:] == fed()
    assert not writes(board, "INSERT INTO lan_admin_audit")
    assert len(board.txns) == 1 and len(board.txns[0]) == 2


def test_a_captain_cannot_change_a_series_once_a_series_it_feeds_has_a_result(client, board):
    board.downstream_played = True
    sign_in(client, CAPTAIN)
    r = post(client, 1, 2)
    assert r.status_code == 403 and "locked" in r.text
    assert board.writes == []


def test_staff_can_correct_a_locked_series_and_it_is_audited(client, board):
    board.downstream_played = True
    as_staff(board, client)
    assert post(client, 0, 2).status_code == 303
    (sql, params), = writes(board, "UPDATE lan_bracket")
    assert "NOT EXISTS" not in sql and params == (0, 2, TEAM_B, "final", "QF1",
                                                    config.edition())
    (_, audit_params), = writes(board, "INSERT INTO lan_result_audit")
    assert audit_params[-1] == STAFF
    staff_rows = [p for _, p in writes(board, "INSERT INTO lan_admin_audit")]
    assert [(p[0], p[2], p[3], p[4], p[5]) for p in staff_rows] == [
        (STAFF, "bracket_result_after_downstream", "bracket:QF1", "2-0", "0-2")]
    assert len(board.txns) == 1 and len(board.txns[0]) == 3


def test_a_staff_report_on_an_unlocked_series_is_not_a_staff_action(client, board):
    as_staff(board, client)
    assert post(client).status_code == 303
    assert writes(board, "UPDATE lan_bracket")
    assert not writes(board, "INSERT INTO lan_admin_audit")


def test_the_lock_is_also_held_in_the_write(board):
    """A captain who passed the check as a later series was reported: the
    write's own guard is what refuses them, and the result log shares it."""
    bracket.report_series("QF1", 1, 2, actor=CAPTAIN)
    (sql, params), (audit_sql, audit_params) = board.writes
    guard, guard_params = bracket.unlocked("QF1")
    assert guard_params == fed()
    assert sql.endswith(f"AND {guard}") and params[-5:] == guard_params
    assert audit_sql.endswith(f"AND {guard}") and audit_params[-5:] == guard_params
    assert "d.status <> 'pending'" in guard
    assert "FROM (SELECT COUNT(*)" in guard


# ── which series lock, read from a real layout ────────────────────────────
def _slots(status_by_key):
    return [{"mkey": m["key"], "source_a": m["a"], "source_b": m["b"],
             "status": status_by_key.get(m["key"], "pending")}
            for m in bracket.layout_for(10)["matches"]]


def test_a_series_fed_only_by_seeds_locks_nothing():
    assert bracket.locked_series(_slots({"QF2": "final", "QF3": "final"})) == set()


def test_a_played_quarterfinal_locks_the_play_in_that_fed_it():
    assert bracket.locked_series(_slots({"PI2": "final", "QF1": "final"})) == {"PI2"}


def test_a_live_semifinal_locks_both_quarterfinals_that_fed_it():
    assert bracket.locked_series(_slots({"QF1": "final", "QF2": "final", "SF1": "live"})) == {
        "PI2", "QF1", "QF2"}


def test_a_loser_slot_locks_its_source_too():
    assert bracket.locked_series(_slots({"LS1": "final"})) == {"QF1", "QF2"}


def test_the_page_hides_the_captains_form_on_a_locked_series():
    tpl = (Path(bracket.__file__).resolve().parent / "templates" / "bracket.html").read_text(
        encoding="utf-8")
    assert "am_captain and not s.locked" in tpl
