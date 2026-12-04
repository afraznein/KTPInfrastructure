"""Result change log + undo for Saturday matches and Sunday series.

Every report/edit captures the prior score state so staff can see who changed
what and roll a disputed result back to its previous value."""
from __future__ import annotations

from . import db


def stmt(scope: str, ref, action: str, prev: dict, new: dict, actor, where: str = "",
         where_params=()):
    """The insert as an unexecuted (sql, params). With `where`, the row is written
    only if that condition still holds, so it can share a guard with its change."""
    params = (scope, str(ref), action,
              prev.get("a"), prev.get("b"), prev.get("winner"), prev.get("status"),
              new.get("a"), new.get("b"), new.get("winner"), new.get("status"), actor)
    cols = ("INSERT INTO lan_result_audit "
            "(scope, ref, action, prev_a, prev_b, prev_winner, prev_status, "
            " new_a, new_b, new_winner, new_status, actor) ")
    marks = ",".join(["%s"] * len(params))
    if where:
        return f"{cols}SELECT {marks} FROM DUAL WHERE {where}", (*params, *where_params)
    return f"{cols}VALUES ({marks})", params


def log(scope: str, ref, action: str, prev: dict, new: dict, actor) -> None:
    """Record a result change. prev/new are {a, b, winner, status} snapshots."""
    db.execute(*stmt(scope, ref, action, prev, new, actor))


def recent(limit: int = 200) -> list[dict]:
    return db.query_all(
        "SELECT * FROM lan_result_audit ORDER BY id DESC LIMIT %s", (int(limit),)
    )


def undo(audit_id: int, actor, staff_request=None) -> None:
    """Restore the match/series to the prior state captured in this audit row.

    Logs the reversal as its own 'undo' entry in the same transaction; a bracket
    undo re-seats the series it feeds, and those lose any result they had."""
    a = db.query_one("SELECT * FROM lan_result_audit WHERE id=%s", (audit_id,))
    if not a:
        raise ValueError("No such audit entry.")
    status = a["prev_status"] or "pending"
    restored = {"a": a["prev_a"], "b": a["prev_b"], "winner": a["prev_winner"], "status": status}
    if a["scope"] == "schedule":
        cur = db.query_one(
            "SELECT score_a, score_b, winner_team_id, status FROM lan_schedule WHERE id=%s", (a["ref"],)
        )
        if not cur:
            raise ValueError("That match no longer exists.")
        stmts = [(
            "UPDATE lan_schedule SET score_a=%s, score_b=%s, winner_team_id=%s, status=%s WHERE id=%s",
            (a["prev_a"], a["prev_b"], a["prev_winner"], status, a["ref"]),
        )]
    else:
        from . import admin_audit, bracket
        cur = db.query_one(
            "SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status "
            "FROM lan_bracket WHERE mkey=%s", (a["ref"],)
        )
        if not cur:
            raise ValueError("That series no longer exists.")
        # A reset marks where the series' pairing changed; a result logged at or
        # before it was played by other teams.
        if db.query_one(
                "SELECT id FROM lan_result_audit WHERE scope='bracket' AND ref=%s "
                "AND action='reset' AND id>=%s LIMIT 1", (a["ref"], audit_id)) or (
                a["prev_winner"] is not None
                and a["prev_winner"] not in (cur["team_a_id"], cur["team_b_id"])):
            raise ValueError("That result was for a different pairing — this series' teams "
                             "have changed since. Enter the result again instead.")
        stmts = [(
            "UPDATE lan_bracket SET score_a=%s, score_b=%s, winner_team_id=%s, status=%s WHERE mkey=%s",
            (a["prev_a"], a["prev_b"], a["prev_winner"], status, a["ref"]),
        )]
        if staff_request is not None and bracket.series_locked(a["ref"]):
            was = "pending" if cur["score_a"] is None else f"{cur['score_a']}-{cur['score_b']}"
            now = "pending" if a["prev_a"] is None else f"{a['prev_a']}-{a['prev_b']}"
            stmts.append(admin_audit.stmt_request(
                staff_request, "bracket_result_after_downstream", f"bracket:{a['ref']}", was, now))
        stmts += bracket.cascade_stmts(
            a["ref"], {"score_a": a["prev_a"], "score_b": a["prev_b"],
                       "winner_team_id": a["prev_winner"], "status": status},
            actor, staff_request)
    stmts.append(stmt(a["scope"], a["ref"], "undo",
                      {"a": cur["score_a"], "b": cur["score_b"], "winner": cur["winner_team_id"],
                       "status": cur["status"]}, restored, actor))
    db.execute_all(stmts)
    if a["scope"] == "bracket":
        from . import bracket
        bracket.resolve_dependents()
