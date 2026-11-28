"""Generated match reports, read from ktp_lan. Nothing here writes.

The batch (tools/build_lan_reports.py) stores the generator's public-report-v1
document; this shapes it for the pages. Callers decide visibility BEFORE calling
anything here, so an unpublished report is never read on a public request."""
from __future__ import annotations

import json

from . import auth, db, seeding

FLAG = "stats_published"
SECTIONS = ("box", "weapons", "duels")


def access(request) -> tuple[bool, bool] | None:
    """(is_staff, published), or None when this viewer may not see any report.
    Fails closed: a DB blip reads as unpublished, and an auth error as public."""
    try:
        published = seeding.is_published(FLAG)
    except Exception:
        published = False
    try:
        staff = auth.is_admin(request)
    except Exception:
        staff = False
    if not (staff or published):
        return None
    return staff, published


def _released_clause(include_unreleased: bool) -> str:
    return "" if include_unreleased else " AND b.released_at IS NOT NULL"


def report_row(match_key: str, include_unreleased: bool) -> dict | None:
    return db.query_one(
        "SELECT r.match_key, r.edition, r.day, r.map_name, r.team_a, r.team_b, "
        "r.contract_version, r.payload, b.released_at FROM lan_match_reports r "
        "JOIN lan_report_batches b ON b.edition = r.edition AND b.day = r.day "
        "WHERE r.match_key=%s" + _released_clause(include_unreleased),
        (match_key,))


def listing(include_unreleased: bool) -> list[dict]:
    return db.query_all(
        "SELECT r.match_key, r.edition, r.day, r.map_name, r.team_a, r.team_b, "
        "b.released_at FROM lan_match_reports r "
        "JOIN lan_report_batches b ON b.edition = r.edition AND b.day = r.day "
        "WHERE 1=1" + _released_clause(include_unreleased) +
        " ORDER BY r.day, r.match_key")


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
