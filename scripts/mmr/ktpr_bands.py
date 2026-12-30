"""Where a player's season KTPR sits among the players of their division.

The weekly ratings job builds this and not the report host, because the
division is a property of the fixture, which only the website holds. The
season value is the leaderboard's own method (ktpr_season) run over the
per-map ratings in the published reports, so a placement and the leaderboard
cannot be two different ratings.

A division's teams play only each other. The season value therefore compares
players inside one division and says nothing between two, which is why the
placement is per division and never league-wide.

Rows carry the name the report publishes, never a player id or a Steam id,
like the ratings payload. Stdlib-only: the report host imports this to check
a file before it writes one.
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # scripts/: ktpr_season
from ktpr_season import build_ktpr_v22  # noqa: E402

AGGREGATE_KIND = "ktpr_division_bands"
# Maps in the division, not in the season: a placement among Gold players
# needs Gold maps behind it. Operator ruling.
MIN_MAPS = 5
# Only the top groups get a name, by operator ruling: nobody is publicly
# labelled as the bottom of a division. Highest bar first.
LABELS = (("top_10", 90.0), ("top_25", 75.0))
# Published as a plain average with its margin and no direction. On a full
# season the last five maps predicted the next one worse than every earlier map
# did, and "up" or "down" against a player's own earlier maps fired as often
# as luck alone would. A direction label would name noise.
RECENT_MAPS = 5

_TOP = {"kind", "provisional", "notice", "method_version", "definition_versions",
        "min_maps", "labels", "recent_maps", "recent_margin", "display_scale", "season_number", "source_report_count",
        "report_schema_version", "rated_players", "placed_players", "divisions"}
_DIVISION = {"name", "played", "players", "withheld", "rows"}
_ROW = {"name", "maps", "rating", "rank", "percentile", "label", "recent_rating"}


def _key(name):
    return (name or "").strip().lower() or None


def _label(percentile):
    return next((name for name, bar in LABELS if percentile >= bar), None)


def build_by_division(reports, *, season_number, report_schema_version):
    """reports: [{"division": name, "ktpr": the report's ratings.ktpr_v2}].

    Deterministic for the same reports, so an unchanged week imports as no
    new revision.
    """
    shaped, scale, names = [], None, {}
    maps = defaultdict(Counter)
    played = defaultdict(list)     # (division, player) -> [(started_at, published rating)]
    for report in reports:
        block = report.get("ktpr") or {}
        division = report.get("division")
        players = [p for p in block.get("players") or []
                   if _key(p.get("name")) and isinstance(p.get("rating"), (int, float))]
        if block.get("status") != "available" or not division or not players:
            continue
        scale = (block.get("display_scale") or {}).get("rating") or {}
        center, per_z = scale.get("center", 0.0), scale.get("per_z") or 1.0
        for p in players:
            names[_key(p["name"])] = p["name"].strip()
            maps[division][_key(p["name"])] += 1
            played[division, _key(p["name"])].append((report.get("started_at"), p["rating"]))
        # ponytail: a published rating at the display floor reads as the floor,
        # not the lower value behind it. Read the engine-side rating instead if
        # floored rows ever appear in number.
        shaped.append({"shadow_explorations": {"ktpr_v2": {
            "definition_version": block.get("definition_version"),
            "players": [{"player_id": _key(p["name"]), "team": p.get("team"),
                         "rating": (p["rating"] - center) / per_z} for p in players]}}})

    season = build_ktpr_v22(shaped)
    rating = {p["player_id"]: p["rating"] for p in season["players"]}
    center, per_z = (scale or {}).get("center", 0.0), (scale or {}).get("per_z") or 1.0
    floor = (scale or {}).get("floor")

    def shown(z):
        value = center + per_z * z
        return round(value if floor is None else max(floor, value), 2)

    # "Last five" needs an order. Without a start time on every map there is
    # none, and the recent average is withheld for everyone.
    dated = all(stamp for games in played.values() for stamp, _ in games)
    # What a five-map average moves by on luck alone: the spread of one map's
    # rating around its player's own mean, pooled over every player.
    squares = freedom = 0
    for games in played.values():
        mean = sum(v for _, v in games) / len(games)
        squares += sum((v - mean) ** 2 for _, v in games)
        freedom += len(games) - 1

    def recent(division, k):
        games = sorted(played[division, k])[-RECENT_MAPS:] if dated else []
        return round(sum(v for _, v in games) / RECENT_MAPS, 2) if len(games) == RECENT_MAPS else None

    divisions = []
    for division in sorted(maps):
        placed = sorted((k for k, n in maps[division].items() if n >= MIN_MAPS),
                        key=lambda k: (-rating[k], k))
        values = [rating[k] for k in placed]
        rows = []
        for k in placed:
            below = sum(1 for v in values if v < rating[k])
            equal = sum(1 for v in values if v == rating[k])
            # Mid-rank, so two tied players share one percentile and the top
            # of a division is never "100% of players are below me".
            percentile = round(100.0 * (below + 0.5 * equal) / len(values), 1)
            rows.append({"name": names[k], "maps": maps[division][k],
                         "rating": shown(rating[k]),
                         "rank": 1 + sum(1 for v in values if v > rating[k]),
                         "percentile": percentile, "label": _label(percentile),
                         "recent_rating": recent(division, k)})
        divisions.append({"name": division, "played": len(maps[division]),
                          "players": len(rows),
                          "withheld": len(maps[division]) - len(rows), "rows": rows})
    return {
        "kind": AGGREGATE_KIND,
        "provisional": True,
        "notice": ("Provisional placement: recomputed from the whole season every "
                   "week, so a player's percentile can change after the fact."),
        "method_version": season["method_version"],
        "definition_versions": season["definition_versions"],
        "min_maps": MIN_MAPS,
        "labels": [{"label": name, "min_percentile": bar} for name, bar in LABELS],
        "recent_maps": RECENT_MAPS,
        "recent_margin": (round((squares / freedom / RECENT_MAPS) ** 0.5, 2)
                          if dated and freedom else None),
        "display_scale": {"rating": dict(scale or {})},
        "season_number": int(season_number),
        "source_report_count": len(shaped),
        "report_schema_version": int(report_schema_version),
        "rated_players": len(season["players"]),
        "placed_players": sum(d["players"] for d in divisions),
        "divisions": divisions,
    }


def _int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_for_import(payload):
    """Problems that should stop this payload being written. [] means fine.

    The shape is closed: a key the builder does not write is refused, so an id
    cannot ride in under a new field name.
    """
    if not isinstance(payload, dict):
        return ["payload is not an object"]
    if payload.get("kind") != AGGREGATE_KIND:
        return [f"kind is {payload.get('kind')!r}, expected {AGGREGATE_KIND!r}"]
    problems = []
    if set(payload) != _TOP:
        problems.append(f"top-level keys differ from the builder's: {sorted(set(payload) ^ _TOP)}")
    problems += [f"{field} is not an integer"
                 for field in ("season_number", "source_report_count", "report_schema_version",
                               "min_maps", "recent_maps", "rated_players", "placed_players")
                 if not _int(payload.get(field))]
    if not (payload.get("recent_margin") is None or _number(payload["recent_margin"])):
        problems.append("recent_margin is not a number")
    known_labels = {name for name, _ in LABELS}
    divisions = payload.get("divisions")
    if not isinstance(divisions, list) or not divisions:
        return problems + ["payload carries no divisions"]
    for division in divisions:
        if not isinstance(division, dict) or set(division) != _DIVISION:
            problems.append("a division's keys differ from the builder's")
            continue
        where = f"division {division.get('name')!r}"
        rows = division["rows"]
        if not isinstance(division["name"], str) or not division["name"]:
            problems.append("a division has no name")
        if not isinstance(rows, list) or not _int(division["players"]) \
                or division["players"] != len(rows):
            problems.append(f"{where}: players does not count its rows")
            continue
        for row in rows:
            if not isinstance(row, dict) or set(row) != _ROW:
                problems.append(f"{where}: a row's keys differ from the builder's")
            elif not (isinstance(row["name"], str) and row["name"].strip()
                      and _int(row["maps"]) and _int(row["rank"])
                      and _number(row["rating"]) and _number(row["percentile"])
                      and 0 <= row["percentile"] <= 100
                      and (row["label"] is None or row["label"] in known_labels)
                      and (row["recent_rating"] is None or _number(row["recent_rating"]))):
                problems.append(f"{where}: a row holds a value of the wrong kind")
    return problems
