"""Generated match reports, read from ktp_lan. Nothing here writes.

The batch (tools/build_lan_reports.py) stores the generator's public-report-v1
document; this shapes it for the pages. The visibility rule is in the WHERE
clause, so a report this viewer may not see is never read."""
from __future__ import annotations

import json

from . import auth, config, db, seeding

FLAG = "stats_published"
# lan_report_scope.decision for a report whose game could not be told apart.
UNLINKED = "unlinked"
SECTIONS = ("box", "weapons", "duels")


def access(request) -> tuple[bool, bool]:
    """(is_staff, published). `published` gates only the current edition.
    Fails closed: a DB blip reads as unpublished, and an auth error as public."""
    try:
        published = seeding.is_published(FLAG)
    except Exception:
        published = False
    try:
        staff = auth.is_admin(request)
    except Exception:
        staff = False
    return staff, published


def _visible(staff: bool, published: bool) -> tuple[str, tuple]:
    """Staff see every batch. The public sees released batches, and the current
    edition's only once stats_published is on."""
    if staff:
        return "", ()
    if published:
        return " AND b.released_at IS NOT NULL", ()
    return " AND b.released_at IS NOT NULL AND r.edition <> %s", (config.edition(),)


def publicly_visible(row: dict, published: bool) -> bool:
    return row.get("released_at") is not None and (
        published or row["edition"] != config.edition())


def report_row(match_key: str, staff: bool, published: bool) -> dict | None:
    clause, params = _visible(staff, published)
    return db.query_one(
        "SELECT r.match_key, r.edition, r.day, r.map_name, r.team_a, r.team_b, "
        "r.contract_version, r.payload, r.schedule_id, r.bracket_id, b.released_at "
        "FROM lan_match_reports r "
        "JOIN lan_report_batches b ON b.edition = r.edition AND b.day = r.day "
        "WHERE r.match_key=%s" + clause,
        (match_key, *params))


def listing(staff: bool, published: bool) -> list[dict]:
    clause, params = _visible(staff, published)
    return db.query_all(
        "SELECT r.match_key, r.edition, r.day, r.map_name, r.team_a, r.team_b, "
        "b.released_at FROM lan_match_reports r "
        "JOIN lan_report_batches b ON b.edition = r.edition AND b.day = r.day "
        "WHERE 1=1" + clause +
        " ORDER BY r.day, r.match_key", params)


def held(edition: str | None = None) -> list[dict]:
    """Matches the batch left out, for staff. Empty if the table is not there yet."""
    try:
        return db.query_all(
            "SELECT match_key, day, reason, detail, by_staff FROM lan_report_scope "
            "WHERE edition=%s AND decision='hold' ORDER BY day, match_key",
            (edition or config.edition(),)) or []
    except Exception:
        return []


def _json(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except ValueError:
        return None


def failed_list(raw) -> list[dict]:
    """A batch's failed matches as [{match_key, reason}]. Older batches stored
    bare match keys, which read here with no reason."""
    out = []
    for item in _json(raw) or []:
        if isinstance(item, dict) and item.get("match_key"):
            out.append({"match_key": str(item["match_key"]), "reason": item.get("reason")})
        elif isinstance(item, str) and item:
            out.append({"match_key": item, "reason": None})
    return out


def batches(edition: str | None = None) -> list[dict]:
    """Each day's batch of an edition, for staff. Empty if it cannot be read."""
    try:
        rows = db.query_all(
            "SELECT day, matches, failed, built_at, released_at, released_by "
            "FROM lan_report_batches WHERE edition=%s ORDER BY day",
            (edition or config.edition(),)) or []
    except Exception:
        return []
    return [dict(r, failed=failed_list(r.get("failed"))) for r in rows]


def report_notes(edition: str | None = None) -> dict[str, dict]:
    """{match key: {fallback_names, linked, why}} for staff; `why` says which games
    an untied report could be. Empty if the columns are not there yet, so the page
    still renders before the migration."""
    try:
        rows = db.query_all(
            "SELECT match_key, fallback_names, schedule_id, bracket_id FROM lan_match_reports "
            "WHERE edition=%s", (edition or config.edition(),)) or []
    except Exception:
        return {}
    try:
        why = {r["match_key"]: r["detail"] for r in db.query_all(
            "SELECT match_key, detail FROM lan_report_scope WHERE edition=%s AND decision=%s",
            (edition or config.edition(), UNLINKED)) or []}
    except Exception:
        why = {}
    return {r["match_key"]: {
        "why": why.get(r["match_key"]),
        "fallback_names": [str(n) for n in _json(r.get("fallback_names")) or []],
        "linked": r.get("schedule_id") is not None or r.get("bracket_id") is not None,
    } for r in rows}


def _payload(row: dict) -> dict:
    raw = row["payload"]
    return json.loads(raw) if isinstance(raw, (str, bytes)) else raw


def duel_grid(report: dict) -> dict:
    """Team A down the side, team B across; each cell is (row's kills on the
    column, the column's kills on the row). Team kills are listed apart."""
    duels = report.get("duels") or []
    players = report.get("players") or []
    rows = [p["name"] for p in players if p["team_key"] == "team_a"]
    cols = [p["name"] for p in players if p["team_key"] == "team_b"]
    kills = {}
    for d in duels:
        if d["cross_team"]:
            kills[(d["killer_name"], d["victim_name"])] = d["kills"]
    cells = [[(kills.get((r, c), 0), kills.get((c, r), 0)) for c in cols] for r in rows]
    net = [sum(a - b for a, b in row) for row in cells]
    team_kills = [d for d in duels if not d["cross_team"]]
    return {"rows": rows, "cols": cols, "cells": cells, "net": net,
            "team_kills": team_kills, "present": "duels" in report}


def page(row: dict) -> dict:
    report = _payload(row)
    teams = report["teams"]
    return {
        "key": row["match_key"],
        "day": row["day"],
        "map": report["match"]["map_name"].removeprefix("dod_"),
        "duration": report["match"].get("duration_seconds"),
        "halves": report["match"]["halves_played"],
        "teams": teams,
        "players": report["players"],
        "weapons": report.get("weapons"),
        "duels": duel_grid(report),
        "released": row.get("released_at") is not None,
        "status": report.get("status"),
    }
