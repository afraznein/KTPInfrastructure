"""A captain can tell staff a reported score is wrong.

A reported result is final at once. The other captain is shown it, can flag
it, and staff see the flag; nothing here changes a score."""
from __future__ import annotations

from . import db
from .config import edition

NOTE_MAX = 240
SCOPES = ("schedule", "bracket")
REPORTED = ("This result is already reported, and only staff can change it now. "
            "If it is wrong, flag it to staff.")
# Held in the write itself: two captains reporting at the same moment both pass the check.
UNCHANGED = "COALESCE(score_a,-1)=%s AND COALESCE(score_b,-1)=%s AND status=%s"


class AlreadyReported(ValueError):
    """A captain may not write over a score somebody else reported."""


def unchanged_params(row: dict) -> tuple:
    return (*(-1 if row[k] is None else row[k] for k in ("score_a", "score_b")), row["status"])


def _only_adds_maps(row: dict, sa: int, sb: int) -> bool:
    """A series still being played goes on from the score that stands, whoever reported it."""
    was_a, was_b = row["score_a"], row["score_b"]
    return (row["status"] not in ("pending", "final") and was_a is not None and was_b is not None
            and sa >= was_a and sb >= was_b and (sa, sb) != (was_a, was_b))


def may_report(scope: str, ref, row: dict, sa: int, sb: int, me) -> bool:
    """Whether a captain's score replaces nothing, their own report, or an earlier map count."""
    if row["status"] == "pending":
        return True
    return _only_adds_maps(row, sa, sb) or (me is not None and last_reporter(scope, ref) == int(me))


def beaten_to_it(scope: str, ref, me) -> bool:
    """After a captain's write: whether somebody else's report is the one that stands."""
    try:
        return last_reporter(scope, ref) not in (None, int(me))
    except Exception:
        return False  # the report is saved; a failed read must not say otherwise


def closed_to(scope: str, rows: list[dict], ident: dict | None) -> set[str]:
    """The refs in `rows` whose finished result this captain may only flag."""
    if not ident or not ident.get("is_captain"):
        return set()
    done = [str(r["ref"]) for r in rows if r["status"] == "final"
            and ident["team_id"] in (r["team_a_id"], r["team_b_id"])]
    try:
        reports = last_reports(scope) if done else {}
    except Exception:
        reports = {}  # the write refuses too, so an unread log offers no form
    return {ref for ref in done if (reports.get(ref) or {}).get("actor") != int(ident["discord_id"])}


def match(scope: str, ref) -> dict | None:
    """The two teams and the score as it stands, or None for no such match."""
    if scope == "schedule":
        return db.query_one(
            "SELECT m.round, m.team_a_id, m.team_b_id, m.score_a, m.score_b, m.status, "
            "ta.name AS a_name, tb.name AS b_name FROM lan_schedule m "
            "JOIN lan_teams ta ON ta.id=m.team_a_id JOIN lan_teams tb ON tb.id=m.team_b_id "
            "WHERE m.id=%s AND m.edition=%s", (ref, edition()))
    if scope == "bracket":
        return db.query_one(
            "SELECT b.team_a_id, b.team_b_id, b.score_a, b.score_b, b.status, "
            "ta.name AS a_name, tb.name AS b_name FROM lan_bracket b "
            "LEFT JOIN lan_teams ta ON ta.id=b.team_a_id LEFT JOIN lan_teams tb ON tb.id=b.team_b_id "
            "WHERE b.mkey=%s AND b.edition=%s", (ref, edition()))
    return None


def stands(scope: str, ref) -> str:
    """The result as it stands: 'Alpha 2–0 Bravo', or 'no-show, Alpha wins'."""
    m = db.query_one(
        "SELECT m.score_a, m.score_b, m.status, m.winner_team_id, m.team_a_id, ta.name AS a_name, "
        f"tb.name AS b_name FROM {'lan_schedule' if scope == 'schedule' else 'lan_bracket'} m "
        "JOIN lan_teams ta ON ta.id=m.team_a_id JOIN lan_teams tb ON tb.id=m.team_b_id "
        f"WHERE m.{'id' if scope == 'schedule' else 'mkey'}=%s AND m.edition=%s", (ref, edition()))
    if not m:
        return ""
    if m["score_a"] is None:
        from . import forfeits
        kind = forfeits.label(m, ref, forfeits.kinds(scope)).lower()
        won = m["a_name"] if m["winner_team_id"] == m["team_a_id"] else m["b_name"]
        return f"{kind}, {won} wins" if kind else ""
    return f"{m['a_name']} {m['score_a']}–{m['score_b']} {m['b_name']}"


def last_reports(scope: str) -> dict[str, dict]:
    """{ref: the newest result-log row} for one scope: who set the score that stands."""
    rows = db.query_all(
        "SELECT a.ref, a.actor, a.new_a, a.new_b, a.created_at FROM lan_result_audit a "
        "JOIN (SELECT ref, MAX(id) AS id FROM lan_result_audit WHERE edition=%s AND scope=%s "
        "GROUP BY ref) l ON l.id = a.id", (edition(), scope)) or []
    return {str(r["ref"]): r for r in rows}


def last_reporter(scope: str, ref) -> int | None:
    row = db.query_one(
        "SELECT actor FROM lan_result_audit WHERE edition=%s AND scope=%s AND ref=%s "
        "ORDER BY id DESC LIMIT 1", (edition(), scope, str(ref)))
    return int(row["actor"]) if row and row["actor"] is not None else None


def open_flags() -> list[dict]:
    """Unresolved flags for the running edition, oldest first."""
    return db.query_all(
        "SELECT id, scope, ref, team_id, flagged_by, flagged_name, score_a, score_b, note, "
        "created_at FROM lan_result_flags WHERE edition=%s AND resolved_at IS NULL ORDER BY id",
        (edition(),)) or []


def notices(scope: str, rows: list[dict], ident: dict | None) -> list[dict]:
    """Scores someone else reported for this captain's team, each with whether
    this team has already flagged it. `rows` are the page's own matches, as
    {ref, team_a_id, team_b_id, a_name, b_name, score_a, score_b, label}."""
    if not ident or not ident.get("is_captain"):
        return []
    mine = [r for r in rows if ident["team_id"] in (r["team_a_id"], r["team_b_id"])
            and r["score_a"] is not None and r["score_b"] is not None]
    if not mine:
        return []
    try:
        reports = last_reports(scope)
        flagged = {(f["scope"], str(f["ref"])) for f in open_flags()
                   if f["team_id"] == ident["team_id"]}
    except Exception:
        return []  # the notice is an extra; the page it sits on must still render
    out = []
    for r in mine:
        rep = reports.get(str(r["ref"]))
        if not rep or rep["actor"] is None or int(rep["actor"]) == int(ident["discord_id"]):
            continue
        out.append(dict(r, scope=scope, flagged=(scope, str(r["ref"])) in flagged))
    return out


def tell_other_captain(scope: str, ref, other_team_id, sa: int, sb: int, page_url: str) -> int:
    """DM the captain who did not report. Returns how many were sent; never
    raises, because the result it describes is already stored."""
    from . import notify
    try:
        m = match(scope, ref) or {}
    except Exception:
        m = {}
    return notify.notify_captains(
        [other_team_id],
        f"The other captain reported **{notify.md(m.get('a_name') or 'your match')} {sa}-{sb} "
        f"{notify.md(m.get('b_name') or '')}**. It stands as reported. If it is wrong, flag it to staff "
        f"here: {page_url}")


def label(scope: str, ref, m: dict) -> str:
    """For a Discord message: the team names are typed text, so they are escaped."""
    from .notify import md
    what = f"match {ref}" if scope == "schedule" else f"series {ref}"
    return f"{what}: {md(m.get('a_name') or '?')} v {md(m.get('b_name') or '?')}"
