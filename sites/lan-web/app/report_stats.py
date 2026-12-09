"""The player leaderboard: every released report of an edition, pooled per player.

Nothing here writes, and nothing is stored: the board is recomputed from the
same rows the match report pages read, under the same visibility rule, so a
report the viewer may not see contributes nothing. No rating is computed."""
from __future__ import annotations

import json
import re

from . import config, db, match_reports

# Summed across a player's matches, in column order.
COUNTERS = ("kills", "deaths", "assists", "headshots", "damage_dealt", "capture_credits",
            "cap_breaks", "team_kills", "shots", "hits")
# Recorded only where the stats database knows the action and the game server
# emits it. A pool with none recorded shows no column for them.
HUD_FED = ("assists", "cap_breaks")
LABELS = {"kills": "kills", "deaths": "deaths", "assists": "assists", "headshots": "headshots",
          "damage_dealt": "damage", "capture_credits": "captures", "cap_breaks": "cap breaks",
          "team_kills": "team kills", "shots": "shots", "hits": "hits"}
SORTS = ("kills", "deaths", "plus_minus", "kd", "assists", "headshots", "hs_pct", "damage_dealt",
         "damage_per_match", "capture_credits", "cap_breaks", "accuracy", "team_kills", "matches")
_EDITION = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def edition_or_current(raw) -> str:
    raw = (raw or "").strip().lower()
    return config.canonical_edition(raw) if _EDITION.fullmatch(raw) else config.edition()


def rows(edition: str, staff: bool, published: bool) -> list[dict]:
    """The official reports of one edition this viewer may see, oldest first."""
    clause, params = match_reports._visible(staff, published)
    return db.query_all(
        "SELECT r.match_key, r.day, r.payload, r.player_ids, b.released_at "
        "FROM lan_match_reports r "
        "JOIN lan_report_batches b ON b.edition = r.edition AND b.day = r.day "
        "WHERE r.edition=%s AND r.official=1" + clause + " ORDER BY r.day, r.match_key",
        (edition, *params)) or []


def _json(raw):
    if raw is None:
        return None
    return json.loads(raw) if isinstance(raw, (str, bytes)) else raw


def _available(player: dict, metric: str) -> bool:
    status = (player.get("metric_status") or {}).get(metric) or {}
    return status.get("availability", "available") == "available" and player.get(metric) is not None


def pool(report_rows: list[dict]) -> dict:
    """{players, weapons, matches, missing, partial} for a set of report rows.

    A player is one roster row where the batch recorded it, else one name. A
    metric a report marks unavailable adds nothing, and is counted so the page
    can say which columns are incomplete."""
    players: dict = {}
    weapons: dict = {}
    seen = {m: 0 for m in COUNTERS}      # player-matches where the metric was available
    lines = 0
    for row in report_rows:
        report = _json(row["payload"])
        ids = _json(row.get("player_ids")) or {}
        teams = {t["team_key"]: t["display_name"] for t in report.get("teams", [])}
        key_of = {}
        for p in report.get("players", []):
            pid = ids.get(p["name"])
            key = ("id", int(pid)) if pid is not None else ("name", p["name"])
            key_of[p["name"]] = key
            entry = players.setdefault(key, {"matches": 0, **{m: 0 for m in COUNTERS},
                                             "counted": {m: 0 for m in COUNTERS}})
            # The newest report's spelling wins: rows arrive oldest first.
            entry["name"], entry["team"] = p["name"], teams.get(p["team_key"], "")
            entry["matches"] += 1
            lines += 1
            for m in COUNTERS:
                if _available(p, m):
                    entry[m] += int(p[m])
                    entry["counted"][m] += 1
                    seen[m] += 1
        for w in report.get("weapons") or []:
            entry = weapons.setdefault(w["weapon"], {"weapon": w["weapon"], "kills": 0, "headshots": 0,
                                                     "damage_dealt": 0, "shots": 0, "hits": 0,
                                                     "by_player": {}})
            for m in ("kills", "headshots", "damage_dealt", "shots", "hits"):
                entry[m] += int(w.get(m) or 0)
            who = key_of.get(w["name"], ("name", w["name"]))
            entry["by_player"][who] = entry["by_player"].get(who, 0) + int(w.get("kills") or 0)

    missing = [m for m in COUNTERS if lines and seen[m] == 0]
    # Recorded as available, yet nobody in the whole pool has one: the server never emitted it.
    missing += [m for m in HUD_FED if m not in missing and lines
                and not any(p[m] for p in players.values())]
    partial = [m for m in COUNTERS if m not in missing and 0 < seen[m] < lines]

    out = []
    for key, p in players.items():
        p["plus_minus"] = p["kills"] - p["deaths"]
        p["kd"] = p["kills"] / p["deaths"] if p["deaths"] else None
        p["hs_pct"] = p["headshots"] / p["kills"] if p["kills"] else None
        p["accuracy"] = p["hits"] / p["shots"] if p["shots"] else None
        p["damage_per_match"] = (p["damage_dealt"] / p["counted"]["damage_dealt"]
                                 if p["counted"]["damage_dealt"] else None)
        out.append(p)

    board = []
    for w in weapons.values():
        top_key = max(w["by_player"], key=lambda k: (w["by_player"][k], str(k)), default=None)
        top = players.get(top_key) if top_key is not None and w["by_player"][top_key] else None
        board.append({"weapon": w["weapon"], "kills": w["kills"], "headshots": w["headshots"],
                      "damage_dealt": w["damage_dealt"],
                      "accuracy": w["hits"] / w["shots"] if w["shots"] else None,
                      "top_name": top["name"] if top else None,
                      "top_kills": w["by_player"][top_key] if top else 0})
    board.sort(key=lambda w: (-w["kills"], w["weapon"]))
    return {"players": out, "weapons": board, "matches": len(report_rows),
            "missing": missing, "partial": partial}


def ordered(players: list[dict], sort: str) -> list[dict]:
    """Highest first; a player with no value for the column sorts last."""
    sort = sort if sort in SORTS else "kills"
    return sorted(players, key=lambda p: (p[sort] is None, -(p[sort] or 0), p["name"].casefold()))
