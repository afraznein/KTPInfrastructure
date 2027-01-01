"""Stat baselines: what a typical player-map looks like, by map, class and division.

Two producers share this module. The report host groups by map and by class
from the reports it stores (`build`). The weekly job, which is the one that
can read a match's division from the website, groups by division and by class
within division from the published reports (`build_by_division`), and that
document is imported on the report host through `validate_for_import`.

One row per player per match with at least MIN_SECONDS observed. A player's
class on a map is the one they spent the most lives on. Nothing here emits a
name or an id. Stdlib only: the report host imports it.
"""
from __future__ import annotations

import statistics
from collections import defaultdict

DIVISION_KIND = "stat_baselines_division"
MIN_SECONDS = 300       # a shorter stint is a cameo, not a rate
LOW_SAMPLE = 60         # player-maps; five matches of twelve
# Read as published, so a baseline compares with the number the match page
# shows for the same player.
PUBLISHED = ("kills_per_minute", "damage_per_minute", "points_per_minute",
             "raw_accuracy", "headshot_rate")
# No published rate exists for these; taken per minute the player was observed.
PER_OBSERVED_MINUTE = {"deaths_per_minute": "deaths",
                       "assists_per_minute": "assists",
                       "capture_credits_per_minute": "capture_credits",
                       "grenade_damage_per_minute": "grenade_damage"}
STATS = PUBLISHED + tuple(PER_OBSERVED_MINUTE)
SPREAD_KEYS = ("n", "mean", "sd", "p10", "p25", "p50", "p75", "p90")


def _spread(values: list[float]) -> dict:
    n = len(values)
    if n < 2:
        return {"n": n, "mean": round(values[0], 4) if n else None, "sd": None,
                "p10": None, "p25": None, "p50": None, "p75": None, "p90": None}
    cuts = statistics.quantiles(values, n=20, method="inclusive")
    return {"n": n, "mean": round(statistics.fmean(values), 4),
            "sd": round(statistics.stdev(values), 4),
            "p10": round(cuts[1], 4), "p25": round(cuts[4], 4),
            "p50": round(cuts[9], 4), "p75": round(cuts[14], 4),
            "p90": round(cuts[17], 4)}


def _share_explained(pairs: list[tuple]) -> float | None:
    """Adjusted share of a stat's variance that the group mean accounts for.
    Tells a reader which baseline is worth comparing against: a stat the map
    does not move gains nothing from a per-map baseline."""
    groups: dict = defaultdict(list)
    for group, value in pairs:
        groups[group].append(value)
    n, k = len(pairs), len(groups)
    if k < 2 or n <= k:
        return None
    mean = statistics.fmean(v for _, v in pairs)
    total = sum((v - mean) ** 2 for _, v in pairs)
    if not total:
        return None
    within = sum((v - statistics.fmean(vs)) ** 2
                 for vs in groups.values() for v in vs)
    return round(1 - (within / (n - k)) / (total / (n - 1)), 3)


def player_rows(report: dict, player_key: str = "player_id") -> list[tuple]:
    """(main class or None, {stat: value}) for each qualifying player of one
    report. `player_key` joins a player to their class rows: the stored report
    carries an id, the published one only the name."""
    lives: dict = defaultdict(lambda: defaultdict(int))
    for c in (report.get("player_classes") or {}).get("rows") or []:
        if c.get("class_code"):
            lives[c.get(player_key)][c["class_code"]] += c.get("lives") or 0
    out = []
    for p in report.get("players") or []:
        seconds = p.get("observed_seconds") or 0
        if seconds < MIN_SECONDS:
            continue
        # The stored report holds MySQL decimals as text.
        values = {s: None if p.get(s) is None else float(p[s]) for s in PUBLISHED}
        for s, field in PER_OBSERVED_MINUTE.items():
            values[s] = (None if p.get(field) is None
                         else p[field] * 60.0 / seconds)
        by_class = lives.get(p.get(player_key))
        # Most lives wins; the code breaks a tie so reruns agree.
        main = (max(by_class.items(), key=lambda kv: (kv[1], kv[0]))[0]
                if by_class else None)
        out.append((main, values))
    return out


def _grouped(rows: list[tuple], key, labels: tuple) -> list[dict]:
    """rows are (group fields..., values); `key` picks a tuple of labels for a
    row or None to leave it out. Largest group first."""
    by: dict = defaultdict(list)
    for row in rows:
        k = key(row)
        if k is not None:
            by[k].append(row[-1])
    return [dict(zip(labels, k))
            | {"player_maps": len(members),
               "low_sample": len(members) < LOW_SAMPLE,
               "stats": {s: _spread([v[s] for v in members if v[s] is not None])
                         for s in STATS}}
            for k, members in sorted(by.items(),
                                     key=lambda kv: (-len(kv[1]), kv[0]))]


def _stats_block(rows: list[tuple], factors: dict) -> dict:
    """factors: {name: function(row) -> group or None}."""
    return {s: {"source": ("published" if s in PUBLISHED
                           else "per_observed_minute"),
                "share_explained": {
                    name: _share_explained(
                        [(pick(r), r[-1][s]) for r in rows
                         if pick(r) is not None and r[-1][s] is not None])
                    for name, pick in factors.items()}}
            for s in STATS}


def build(reports: list[dict]) -> dict:
    """Overall, per map and per class, from the report host's stored reports.
    Division is not a grouping here: it has to come from the website."""
    rows = []          # (map, class code or None, values)
    matches: dict[str, int] = defaultdict(int)
    for r in reports:
        mapname = (r.get("match") or {}).get("map_name") or "?"
        mine = player_rows(r)
        rows += [(mapname, cls, values) for cls, values in mine]
        if mine:
            matches[mapname] += 1
    maps = _grouped(rows, lambda r: (r[0],), ("map",))
    return {
        "min_observed_seconds": MIN_SECONDS,
        "low_sample_below_player_maps": LOW_SAMPLE,
        "player_maps": len(rows),
        "stats": _stats_block(rows, {"map": lambda r: r[0],
                                     "class": lambda r: r[1]}),
        "overall": _grouped(rows, lambda r: (), ())[0]["stats"] if rows
        else {s: _spread([]) for s in STATS},
        "maps": [m | {"matches": matches[m["map"]]} for m in maps],
        "classes": _grouped(rows, lambda r: (r[1],) if r[1] else None,
                            ("class_code",)),
    }


def build_by_division(reports: list[dict], *, season_number: int,
                      report_schema_version: int) -> dict:
    """Per division and per class within a division, from published reports.
    Each report carries its fixture's `division` beside the published body,
    and joins players to class rows by name. Regular season and playoffs are
    pooled by operator ruling."""
    rows = []          # (division, class code or None, values)
    matches: dict[str, int] = defaultdict(int)
    for r in reports:
        division = r.get("division")
        if not division:
            continue
        mine = player_rows(r, player_key="name")
        rows += [(division, cls, values) for cls, values in mine]
        if mine:
            matches[division] += 1
    divisions = _grouped(rows, lambda r: (r[0],), ("division",))
    return {
        "kind": DIVISION_KIND,
        "season_number": season_number,
        "source_report_count": sum(matches.values()),
        "report_schema_version": report_schema_version,
        "min_observed_seconds": MIN_SECONDS,
        "low_sample_below_player_maps": LOW_SAMPLE,
        "player_maps": len(rows),
        "stats": _stats_block(rows, {"division": lambda r: r[0]}),
        "divisions": [d | {"matches": matches[d["division"]]} for d in divisions],
        "class_divisions": _grouped(
            rows, lambda r: (r[0], r[1]) if r[1] else None,
            ("division", "class_code")),
    }


_TOP = {"kind", "season_number", "source_report_count", "report_schema_version",
        "min_observed_seconds", "low_sample_below_player_maps", "player_maps",
        "stats", "divisions", "class_divisions"}
_ROW = {"division", "class_code", "matches", "player_maps", "low_sample", "stats"}


def validate_for_import(payload) -> list[str]:
    """Problems that stop the report host importing a division document; empty
    when it is safe. The shape is closed: a key this module does not write is
    refused, which is also what keeps a name or an id from riding along."""
    if not isinstance(payload, dict):
        return ["payload is not an object"]
    problems = []
    if payload.get("kind") != DIVISION_KIND:
        problems.append(f"kind is {payload.get('kind')!r}, expected {DIVISION_KIND!r}")
    if set(payload) != _TOP:
        problems.append(f"top-level keys differ: {sorted(set(payload) ^ _TOP)}")
    for field in ("season_number", "source_report_count", "report_schema_version",
                  "player_maps"):
        if not isinstance(payload.get(field), int) or isinstance(payload.get(field), bool):
            problems.append(f"{field} is not an integer")
    stats = payload.get("stats")
    if not isinstance(stats, dict) or set(stats) != set(STATS):
        problems.append("stats does not list exactly the known stats")
    if not payload.get("divisions"):
        problems.append("no division rows")
    for section in ("divisions", "class_divisions"):
        rows = payload.get(section)
        if not isinstance(rows, list):
            problems.append(f"{section} is not a list")
            continue
        for row in rows:
            if not isinstance(row, dict) or not set(row) <= _ROW:
                problems.append(f"{section}: a row has keys this document does not define")
                break
            cells = row.get("stats")
            if (not isinstance(cells, dict) or set(cells) != set(STATS)
                    or any(not isinstance(c, dict) or set(c) != set(SPREAD_KEYS)
                           or any(isinstance(v, (str, dict, list)) for v in c.values())
                           for c in cells.values())):
                problems.append(f"{section}: a row's stats are not distributions")
                break
    return problems
