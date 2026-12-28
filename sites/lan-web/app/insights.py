"""Staff insights: the registration funnel and its stalls from the database, and
daily traffic from the file scripts/ktp-lan-traffic.py writes. Counts and ages
only; the visitor side holds no person at all."""
from __future__ import annotations

import datetime
import json
import statistics

from . import checkin, db
from . import registration as reg
from .config import settings

STALE_HOURS = 7 * 24
TRAFFIC_DAYS = 28


def team_rows() -> list[dict]:
    return db.query_all(
        "SELECT t.id, t.name, t.tag, t.registered_by, t.approved_at, t.checked_in_at, "
        "TIMESTAMPDIFF(HOUR, t.registered_at, NOW()) AS age_h, "
        "(SELECT COUNT(*) FROM lan_players p WHERE p.team_id = t.id AND p.edition = t.edition) AS players, "
        "(SELECT COUNT(*) FROM lan_invites i WHERE i.team_id = t.id AND i.edition = t.edition "
        "AND i.accepted_at IS NULL AND i.revoked_at IS NULL) AS open_invites, "
        "(SELECT COUNT(*) FROM lan_players p WHERE p.team_id = t.id AND p.edition = t.edition "
        "AND p.is_sub=0) AS starters, "
        "(SELECT COUNT(p.checked_in_at) FROM lan_players p WHERE p.team_id = t.id "
        "AND p.edition = t.edition AND p.is_sub=0) AS starters_here "
        "FROM lan_teams t WHERE t.edition=%s ORDER BY t.registered_at, t.id", (settings.edition,))


def invite_rows() -> list[dict]:
    return db.query_all(
        "SELECT i.label, i.team_id, i.send_count, i.accepted_at IS NOT NULL AS accepted, "
        "i.revoked_at IS NOT NULL AS revoked, "
        "TIMESTAMPDIFF(HOUR, COALESCE(i.sent_at, i.created_at), NOW()) AS age_h, "
        "TIMESTAMPDIFF(MINUTE, i.created_at, i.accepted_at) AS accept_min "
        "FROM lan_invites i WHERE i.edition=%s ORDER BY i.id", (settings.edition,))


def _sent_back() -> set:
    return {r["target"] for r in db.query_all(
        "SELECT DISTINCT target FROM lan_admin_audit WHERE action='team_unapprove'")}


def _open(inv: dict) -> bool:
    return not inv["accepted"] and not inv["revoked"]


def stalled(teams: list[dict] | None = None, invites: list[dict] | None = None) -> dict:
    """Who is waiting on whom: teams awaiting approval, invites nobody answered,
    and rosters below the seeding minimum. Oldest first. A refused team waits on nobody."""
    teams = [t for t in reg.mark_refused(team_rows() if teams is None else teams) if t["refused"] is None]
    invites = invite_rows() if invites is None else invites
    names = {t["id"]: reg.shown_name(t["name"], t["tag"]) for t in teams}
    back = _sent_back() if any(t["registered_by"] and not t["approved_at"] for t in teams) else set()
    waiting = [dict(t, team=names[t["id"]], sent_back=f"team:{t['id']}" in back)
               for t in teams if t["registered_by"] and not t["approved_at"]]
    waiting.sort(key=lambda t: -(t["age_h"] or 0))
    open_inv = [dict(i, team=names[i["team_id"]]) for i in invites if _open(i) and i["team_id"] in names]
    open_inv.sort(key=lambda i: -(i["age_h"] or 0))
    need = reg.min_roster()
    short = [dict(t, team=names[t["id"]], need=need) for t in teams
             if need and int(t["players"]) < need]
    short.sort(key=lambda t: (int(t["players"]), t["team"].lower()))
    return {
        "waiting": waiting,
        "oldest_waiting_h": waiting[0]["age_h"] if waiting else None,
        "invites": open_inv,
        "stale_invites": sum(1 for i in open_inv if (i["age_h"] or 0) >= STALE_HOURS),
        "short": short,
        "min_roster": need,
    }


def needs_you() -> dict | None:
    """The stall lines for the staff landing page, or None once the event has
    started (nothing left to chase) or when the tables cannot be read."""
    try:
        if reg.event_started():
            return None
        s = stalled()
    except Exception:
        return None
    if not (s["stale_invites"] or s["short"] or s["oldest_waiting_h"] is not None):
        return None
    return {"oldest_waiting_h": s["oldest_waiting_h"], "stale_invites": s["stale_invites"],
            "short": len(s["short"]), "min_roster": s["min_roster"]}


def funnel(teams: list[dict], invites: list[dict]) -> list[tuple[str, int | str]]:
    """Each registration step as (label, count), in the order a team goes through them."""
    players = db.query_one(
        "SELECT COUNT(*) AS n, SUM(accepted_rules_at IS NOT NULL) AS rules "
        "FROM lan_players WHERE edition=%s", (settings.edition,)) or {}
    agents = db.query_one("SELECT COUNT(*) AS n FROM lan_free_agents WHERE edition=%s",
                          (settings.edition,)) or {}
    self_reg = [t for t in reg.mark_refused(teams) if t["registered_by"]]
    accepted = [i for i in invites if i["accepted"]]
    waits = [int(i["accept_min"]) for i in accepted if i["accept_min"] is not None]
    need = reg.min_roster()
    return [
        ("Teams registered by a captain", len(self_reg)),
        ("Teams added by staff", len(teams) - len(self_reg)),
        ("Invites sent", len(invites)),
        ("Invites accepted", len(accepted)),
        ("Invites still open", sum(1 for i in invites if _open(i))),
        ("Invites cancelled", sum(1 for i in invites if i["revoked"] and not i["accepted"])),
        ("Typical time from invite to acceptance",
         hours_text(statistics.median(waits) / 60) if waits else "—"),
        ("Players on rosters", int(players.get("n") or 0)),
        ("Players who accepted the rules", int(players.get("rules") or 0)),
        (f"Teams with {need} or more players" if need else "Teams with players",
         sum(1 for t in teams if int(t["players"]) >= max(need, 1))),
        ("Teams approved", sum(1 for t in self_reg if t["approved_at"])),
        ("Teams waiting for approval", sum(1 for t in self_reg if not t["approved_at"] and t["refused"] is None)),
        ("Teams refused", sum(1 for t in self_reg if t["refused"] is not None)),
        ("Teams checked in", sum(1 for t in teams if checkin.team_in(
            t["checked_in_at"], int(t.get("starters") or 0), int(t.get("starters_here") or 0)))),
        ("Free agents listed", int(agents.get("n") or 0)),
    ]


def hours_text(h) -> str:
    """'5 hours', '3 days'. Days once it passes two, since that is how staff chase."""
    if h is None:
        return "unknown"
    h = float(h)
    if h < 1:
        return "under an hour"
    if h < 48:
        n = int(round(h))
        return f"{n} hour{'' if n == 1 else 's'}"
    n = int(h // 24)
    return f"{n} days"


# --- traffic ---------------------------------------------------------------

def load_traffic(path: str | None = None, days: int = TRAFFIC_DAYS,
                 today: datetime.date | None = None) -> dict:
    """The newest `days` rows of the traffic file, and whether the file can be trusted."""
    path = path or settings.insights_file
    today = today or datetime.date.today()
    try:
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh if x.strip()]
    except FileNotFoundError:
        return {"state": "missing", "rows": [], "path": path}
    except (OSError, ValueError):
        return {"state": "unreadable", "rows": [], "path": path}
    rows = sorted((r for r in rows if isinstance(r, dict) and isinstance(r.get("day"), str)),
                  key=lambda r: r["day"])[-days:]
    if not rows:
        return {"state": "empty", "rows": [], "path": path}
    newest = datetime.date.fromisoformat(rows[-1]["day"])
    state = "stale" if (today - newest).days > 2 else "ok"
    return {"state": state, "rows": rows, "path": path, "newest": rows[-1]["day"]}


def _sum(rows: list[dict], key: str) -> dict:
    out: dict = {}
    for r in rows:
        for k, v in (r.get(key) or {}).items():
            out[k] = out.get(k, 0) + int(v)
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def week(rows: list[dict]) -> dict:
    """Totals over the last seven rows. Visitors add up per day, so a person who
    came on three days counts three times; the label on the page says so."""
    last = rows[-7:]
    phone = sum(int((r.get("devices") or {}).get("phone", 0)) for r in last)
    desk = sum(int((r.get("devices") or {}).get("desktop", 0)) for r in last)
    return {
        "days": len(last),
        "visitors": sum(int(r.get("visitors", 0)) for r in last),
        "views": sum(int(r.get("views", 0)) for r in last),
        "phone_pct": round(100 * phone / (phone + desk)) if phone + desk else None,
        "groups": _sum(last, "groups"),
        "sources": _sum(last, "sources"),
        "referrers": _sum(last, "referrers"),
        "not_found": sum(int(r.get("not_found", 0)) for r in last),
        "server_errors": sum(int(r.get("server_errors", 0)) for r in last),
    }


def sparkline(values: list[int], width: int = 280, height: int = 40) -> str:
    """Points for an SVG polyline, drawn server-side: the page policy runs no inline script."""
    if len(values) < 2:
        return ""
    top = max(values) or 1
    step = width / (len(values) - 1)
    return " ".join(f"{i * step:.1f},{height - (v / top) * (height - 2) - 1:.1f}"
                    for i, v in enumerate(values))
