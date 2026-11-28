"""Entry-fee paid flag for the current edition: who is confirmed, who has paid.

A flag, not a ledger: lan-web takes no money and stores no payment detail. The
fee amount is the LAN_ENTRY_FEE setting until it is announced.

Confirmed: a roster row that came from no invite (captain, staff-added, placed
free agent) or from an accepted one. Waiting invites have no row at all."""
from __future__ import annotations

from . import admin_audit, db
from .config import settings

CONFIRMED = "(p.invite_id IS NULL OR i.accepted_at IS NOT NULL)"

_ROWS = ("SELECT p.id, p.team_id, p.paid_at, p.paid_by, "
         f"CASE WHEN {CONFIRMED} THEN 1 ELSE 0 END AS confirmed "
         "FROM lan_players p LEFT JOIN lan_invites i ON i.id = p.invite_id "
         "WHERE p.edition=%s")


def player(player_id) -> dict | None:
    """One player in this edition with its paid state and whether it is confirmed."""
    return db.query_one(_ROWS + " AND p.id=%s", (settings.edition, player_id))


def _totals(rows) -> dict:
    confirmed = [r for r in rows if r["confirmed"]]
    paid = sum(1 for r in confirmed if r["paid_at"])
    return {"confirmed": len(confirmed), "paid": paid, "unpaid": len(confirmed) - paid}


def annotate(teams: list[dict]) -> dict:
    """Stamp each roster player with confirmed / paid_at / paid_by, each team with
    its totals, and return the totals across every team in the edition."""
    rows = db.query_all(_ROWS, (settings.edition,))
    by_id = {r["id"]: r for r in rows}
    for t in teams:
        mine = []
        for p in t["players"]:
            r = by_id.get(p["id"]) or {"confirmed": 0, "paid_at": None, "paid_by": None}
            p.update(confirmed=bool(r["confirmed"]), paid_at=r["paid_at"], paid_by=r["paid_by"])
            mine.append(r)
        t["fee"] = _totals(mine)
    return _totals(rows)


def set_paid(request, actor: int, player_id: int, paid: bool) -> None:
    """Flip one player's flag and record it, both or neither. The audit insert is
    guarded on the old state too, so a double click logs no change that did not happen."""
    was = "paid_at IS NOT NULL" if not paid else "paid_at IS NULL"
    sql, params = admin_audit.stmt_request(
        request, "player_paid" if paid else "player_unpaid", f"player:{player_id}",
        "unpaid" if paid else "paid", "paid" if paid else "unpaid")
    head = sql.split(" VALUES ")[0]
    audit = (f"{head} SELECT %s,%s,%s,%s,%s,%s FROM lan_players "
             f"WHERE id=%s AND edition=%s AND {was}",
             (*params, player_id, settings.edition))
    if paid:
        change = ("UPDATE lan_players SET paid_at=NOW(), paid_by=%s "
                  f"WHERE id=%s AND edition=%s AND {was}",
                  (int(actor), player_id, settings.edition))
    else:
        change = ("UPDATE lan_players SET paid_at=NULL, paid_by=NULL "
                  f"WHERE id=%s AND edition=%s AND {was}", (player_id, settings.edition))
    db.execute_all([audit, change])
