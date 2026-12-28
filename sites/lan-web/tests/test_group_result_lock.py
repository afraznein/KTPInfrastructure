"""Group results lock once the bracket is drawn, and no result is final while level.

The bracket's seeding is frozen from the group standings when it is drawn, so a
captain's edit after that changes a table the bracket no longer follows. Staff
can still correct one, and that correction is logged as a staff action."""
import pytest

from app import bracket
from app import schedule as sched
from conftest import sign_in

STAFF = 218890328273321984
CAPTAIN = 486227681885683721
TEAM_A, TEAM_B = 10, 20


@pytest.fixture
def board(fake_db):
    fake_db.admins = []
    fake_db.locked = False
    fake_db.match = {"team_a_id": TEAM_A, "team_b_id": TEAM_B, "score_a": 120,
                     "score_b": 80, "winner_team_id": TEAM_A, "status": "final"}
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                lambda p: {"player_id": 1, "discord_id": CAPTAIN, "discord_name": "cap",
                           "display_name": "cap", "steam_id": "STEAM_0:0:1", "is_captain": 1,
                           "team_id": TEAM_A, "team_name": "A", "team_tag": "A", "seed": 1}
                if p[0] == CAPTAIN else None)
    fake_db.add("SELECT actor FROM lan_result_audit", {"actor": CAPTAIN})
    fake_db.add("FROM lan_schedule WHERE id=%s", lambda p: dict(fake_db.match))
    fake_db.add("FROM lan_bracket WHERE edition=%s LIMIT 1", lambda p: {"x": 1} if fake_db.locked else None)
    return fake_db


def as_staff(board, client):
    board.admins = [{"discord_id": STAFF, "label": "staff"}]
    sign_in(client, STAFF)


def post(client, a=100, b=90):
    return client.post("/schedule/report", data={"match_id": "7", "score_a": str(a),
                                                 "score_b": str(b)}, follow_redirects=False)


def writes(board, prefix):
    return [(sql, p) for sql, p in board.writes if sql.startswith(prefix)]


# ── the lock ──────────────────────────────────────────────────────────────
def test_a_captain_can_report_before_the_bracket_is_drawn(client, board):
    sign_in(client, CAPTAIN)
    assert post(client).status_code == 303
    (sql, params), = writes(board, "UPDATE lan_schedule")
    assert params[:3] == (100, 90, TEAM_A)
    assert sql.endswith(f"AND {sched.UNLOCKED}")
    (audit_sql, _), = writes(board, "INSERT INTO lan_result_audit")
    assert audit_sql.endswith(f"AND {sched.UNLOCKED}")
    assert len(board.txns) == 1 and len(board.txns[0]) == 2


def test_a_captain_cannot_change_a_result_once_the_bracket_is_drawn(client, board):
    board.locked = True
    sign_in(client, CAPTAIN)
    r = post(client)
    assert r.status_code == 403 and "locked" in r.text
    assert board.writes == []


def test_staff_can_correct_a_result_after_the_bracket_is_drawn(client, board):
    board.locked = True
    as_staff(board, client)
    assert post(client, 70, 130).status_code == 303
    (sql, params), = writes(board, "UPDATE lan_schedule")
    assert sched.UNLOCKED not in sql and params[:4] == (70, 130, TEAM_B, STAFF)
    staff_rows = [p for _, p in writes(board, "INSERT INTO lan_admin_audit")]
    assert [(p[0], p[2], p[3], p[4], p[5]) for p in staff_rows] == [
        (STAFF, "schedule_result_after_bracket", "match:7", "120-80", "70-130")]
    assert len(board.txns) == 1 and len(board.txns[0]) == 3


def test_a_staff_report_before_the_bracket_is_not_a_staff_action(client, board):
    as_staff(board, client)
    assert post(client).status_code == 303
    assert writes(board, "UPDATE lan_schedule")
    assert not writes(board, "INSERT INTO lan_admin_audit")


def test_the_lock_is_also_held_in_the_write(board):
    """A captain who passed the check as the bracket was being drawn: the
    write's own guard is what refuses them, and the result log shares it."""
    sched.report_result(7, 3, 1, CAPTAIN)
    (sql, _), (audit_sql, _) = board.writes
    assert "NOT EXISTS (SELECT 1 FROM lan_bracket WHERE edition=%s)" in sql
    assert "NOT EXISTS (SELECT 1 FROM lan_bracket WHERE edition=%s)" in audit_sql


def test_the_page_hides_the_captains_form_once_locked():
    from pathlib import Path
    tpl = (Path(sched.__file__).resolve().parent / "templates" / "schedule.html").read_text(
        encoding="utf-8")
    assert "not results_locked and am_captain" in tpl


# ── a level score is never final ──────────────────────────────────────────
@pytest.mark.parametrize("who", ["captain", "staff"])
def test_a_level_score_is_refused(client, board, who):
    if who == "staff":
        as_staff(board, client)
    else:
        sign_in(client, CAPTAIN)
    from test_any_field_pages import _field
    _field(board, 10)  # the refusal re-renders the schedule page
    r = post(client, 100, 100)
    assert r.status_code == 400 and "§1.10" in r.text
    assert board.writes == []


def test_an_unequal_score_is_the_control(client, board):
    sign_in(client, CAPTAIN)
    assert post(client, 101, 100).status_code == 303


# ── the bracket side ──────────────────────────────────────────────────────
@pytest.fixture
def series(fake_db, monkeypatch):
    row = {"team_a_id": TEAM_A, "team_b_id": TEAM_B, "score_a": None, "score_b": None,
           "winner_team_id": None, "status": "pending"}
    fake_db.add("FROM lan_bracket WHERE mkey=%s", lambda p: dict(row))
    fake_db.add("FROM lan_bracket WHERE edition=%s AND (source_a IN", None)
    monkeypatch.setattr(bracket, "active_by_key", lambda: {"QF1": {"best_of": 3}})
    monkeypatch.setattr(bracket, "resolve_dependents", lambda: None)
    return fake_db


def test_a_series_cannot_be_reported_with_both_sides_at_the_win_count(series):
    with pytest.raises(ValueError, match="only one side"):
        bracket.report_series("QF1", 2, 2)
    assert series.writes == []


@pytest.mark.parametrize("sa,sb,status", [(2, 1, "final"), (1, 1, "live"), (0, 0, "pending")])
def test_the_scores_a_series_can_hold_still_report(series, sa, sb, status):
    bracket.report_series("QF1", sa, sb)
    update = [p for sql, p in series.writes if sql.startswith("UPDATE lan_bracket")]
    assert update[0][3] == status
