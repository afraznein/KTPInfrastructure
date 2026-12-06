"""One LAN match from hlstatsx_lan, shaped into public-report-v1's analytics input.

The nightly batch (tools/build_lan_reports.py) runs the per-match queries below,
hands the rows here, and passes the result to scripts/build_public_report_v1.py.
Nothing here touches a database, so the shaping is testable on synthetic rows.

SteamIDs are read only to join a player to the roster and are dropped before
anything is shaped; the generator's input carries display names and team keys."""
from __future__ import annotations

import importlib.util
import os
from collections import defaultdict
from pathlib import Path
from types import ModuleType

TEAM_KEYS = ("team_a", "team_b")
SLOT_KEY = {1: "team_a", 2: "team_b"}
HIT_GROUPS = ("head", "chest", "stomach", "arms", "legs")
# HLStatsX's codes, not its ids: ids are assigned per database, so a fresh
# hlstatsx_lan numbers them differently.
CAPTURE_CODES = ("dod_control_point", "dod_capture_area")
ASSIST_CODE = "assist"
BREAK_CODE = "cap_break"
# Assists and breaks are counted only where hlstats_Actions knows the code: the
# daemon discards an action it has no row for, so a missing code is not zero.
SPARSE = {"assists": ASSIST_CODE, "cap_breaks": BREAK_CODE}

ALLIED = frozenset({
    "garand", "thompson", "spring", "bar", "30cal", "m1carbine", "greasegun",
    "colt", "bazooka", "amerknife", "garandbutt", "enfield", "sten", "bren",
    "piat", "webley", "fcarbine", "m1",
})
AXIS = frozenset({
    "kar", "k43", "mp40", "mp44", "scopedkar", "mg34", "mg42", "luger",
    "pschreck", "spade", "gerknife", "k43butt", "kar98", "stg44",
})

# The match id is the only parameter. hlstatsx_lan mixes collations, so every
# comparison names one.
C = "COLLATE utf8mb4_unicode_ci"
STEAM_MATCH = (
    "mp.steam_id {c} IN ({col} {c}, REPLACE({col},'STEAM_0:','') {c}, "
    "REPLACE({col},'STEAM_1:','') {c})"
)


def _steam_join(col: str) -> str:
    return STEAM_MATCH.format(c=C, col=col)


QUERIES = {
    "halves": f"SELECT half, map_name, start_time, end_time, "
              f"TIMESTAMPDIFF(SECOND, start_time, end_time) AS secs "
              f"FROM ktp_matches WHERE match_id {C} = %s AND half > 0 ORDER BY half",
    "players": f"SELECT player_id, team, steam_id, player_name FROM ktp_match_players "
               f"WHERE match_id {C} = %s ORDER BY team, player_id",
    "stats": f"SELECT player_id, half, kills, deaths, headshots, team_kills, suicides, "
             f"damage FROM ktp_match_stats WHERE match_id {C} = %s AND half > 0",
    "statsme": f"SELECT playerId AS player_id, half, weapon, SUM(shots) AS shots, "
               f"SUM(hits) AS hits, SUM(headshots) AS headshots, SUM(damage) AS damage, "
               f"SUM(kills) AS kills FROM hlstats_Events_Statsme "
               f"WHERE match_id {C} = %s GROUP BY playerId, half, weapon",
    "statsme2": f"SELECT playerId AS player_id, weapon, SUM(head) AS head, "
                f"SUM(chest) AS chest, SUM(stomach) AS stomach, "
                f"SUM(leftarm + rightarm) AS arms, SUM(leftleg + rightleg) AS legs "
                f"FROM hlstats_Events_Statsme2 WHERE match_id {C} = %s "
                f"GROUP BY playerId, weapon",
    "captures": f"SELECT a.playerId AS player_id, COUNT(*) AS n "
                f"FROM hlstats_Events_PlayerActions a JOIN hlstats_Actions c ON c.id = a.actionId "
                f"WHERE a.match_id {C} = %s AND c.code IN "
                f"('{CAPTURE_CODES[0]}', '{CAPTURE_CODES[1]}') GROUP BY a.playerId",
    # The match record, not the HUD tables: those count warmup too, and nothing
    # fills them while an event is played.
    "assists": f"SELECT a.playerId AS player_id, COUNT(*) AS n "
               f"FROM hlstats_Events_PlayerPlayerActions a JOIN hlstats_Actions c ON c.id = a.actionId "
               f"WHERE a.match_id {C} = %s AND c.code = '{ASSIST_CODE}' GROUP BY a.playerId",
    "breaks": f"SELECT a.playerId AS player_id, COUNT(*) AS n "
              f"FROM hlstats_Events_PlayerActions a JOIN hlstats_Actions c ON c.id = a.actionId "
              f"WHERE a.match_id {C} = %s AND c.code = '{BREAK_CODE}' GROUP BY a.playerId",
    "frags": f"SELECT killerId AS killer_id, victimId AS victim_id, COUNT(*) AS n, "
             f"SUM(headshot) AS hs FROM hlstats_Events_Frags WHERE match_id {C} = %s "
             f"GROUP BY killerId, victimId",
    "teamkills": f"SELECT killerId AS killer_id, victimId AS victim_id, COUNT(*) AS n "
                 f"FROM hlstats_Events_Teamkills WHERE match_id {C} = %s "
                 f"GROUP BY killerId, victimId",
}


# Once per batch, not per match: which of the sparse actions this database records.
RECORDED_ACTIONS = (f"SELECT code FROM hlstats_Actions "
                    f"WHERE code IN ('{ASSIST_CODE}', '{BREAK_CODE}')")


class MatchShapeError(ValueError):
    """This match cannot be shaped; the batch records it and moves on."""


def canonical_steam(value) -> str:
    raw = str(value or "").strip()
    for prefix in ("STEAM_0:", "STEAM_1:"):
        if raw.upper().startswith(prefix):
            return raw[len(prefix):]
    return raw


def generator_path() -> Path:
    override = os.getenv("LAN_REPORT_GENERATOR", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "scripts" / "build_public_report_v1.py"


def load_generator(path: Path | None = None) -> ModuleType:
    path = path or generator_path()
    if not path.is_file():
        raise FileNotFoundError(
            f"report generator not found at {path}; run from a KTPInfrastructure "
            "checkout or set LAN_REPORT_GENERATOR")
    spec = importlib.util.spec_from_file_location("build_public_report_v1", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _n(value) -> int:
    return int(float(value)) if value not in (None, "") else 0


def safe_or_fallback(candidates, fallback: str, generator: ModuleType,
                     taken: set[str]) -> tuple[str, bool]:
    """The first candidate the generator's name check accepts and nobody on the
    team already holds, else the fallback. One bad alias costs one name, not
    the match. Returns (name, used_fallback)."""
    for candidate in candidates:
        if not candidate:
            continue
        try:
            name = generator.safe_display_name(candidate, label="player")
        except generator.PublicContractError:
            continue
        if name not in taken:
            return name, False
    name, n = fallback, 2
    while name in taken:
        name, n = f"{fallback} ({n})", n + 1
    return name, True


def infer_sides(statsme: list[dict], slot_of: dict[int, int], halves: list[int]) -> dict:
    """hlstatsx_lan stores a team slot, not Allies/Axis, so each half's side is
    read off the weapons a slot fired. A slot whose shots do not lean clearly one
    way is `unknown` rather than a guess."""
    votes: dict[tuple[int, int], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in statsme:
        slot = slot_of.get(_n(row["player_id"]))
        if slot is None:
            continue
        weapon = str(row["weapon"]).lower()
        side = "allies" if weapon in ALLIED else "axis" if weapon in AXIS else None
        if side:
            votes[(_n(row["half"]), slot)][side] += _n(row["shots"]) or 1
    sides = {}
    for half in halves:
        for slot in (1, 2):
            v = votes.get((half, slot), {})
            allies, axis = v.get("allies", 0), v.get("axis", 0)
            if max(allies, axis) == 0 or min(allies, axis) / max(allies, axis) >= 0.25:
                sides[(half, slot)] = "unknown"
            else:
                sides[(half, slot)] = "allies" if allies > axis else "axis"
        if sides[(half, 1)] == sides[(half, 2)] != "unknown":
            sides[(half, 1)] = sides[(half, 2)] = "unknown"
    return sides


def build_analytics(match_id: str, rows: dict[str, list[dict]],
                    roster: dict[str, dict], generator: ModuleType) -> tuple[dict, dict]:
    """(analytics input for the generator, a summary for the batch log).

    `roster` maps a canonical SteamID to {"name", "team"} for this edition."""
    halves = [_n(r["half"]) for r in rows.get("halves", [])]
    if not halves:
        raise MatchShapeError(f"{match_id}: no halves recorded")
    if any(r.get("end_time") in (None, "") for r in rows["halves"]):
        raise MatchShapeError(f"{match_id}: a half has not ended")
    map_name = str(rows["halves"][0].get("map_name") or "")
    if map_name and not map_name.startswith("dod_"):
        map_name = "dod_" + map_name

    players: dict[int, dict] = {}
    for r in rows.get("players", []):
        slot = _n(r["team"])
        if slot not in SLOT_KEY:
            continue
        entry = roster.get(canonical_steam(r.get("steam_id"))) or {}
        players[_n(r["player_id"])] = {
            "slot": slot, "roster_name": entry.get("name"),
            "roster_team": entry.get("team"), "game_name": r.get("player_name"),
        }
    if not any(p["slot"] == 1 for p in players.values()) or \
            not any(p["slot"] == 2 for p in players.values()):
        raise MatchShapeError(f"{match_id}: both team slots need players")

    team_names, fallbacks = {}, []
    for slot, key in SLOT_KEY.items():
        counts: dict[str, int] = defaultdict(int)
        for p in players.values():
            if p["slot"] == slot and p["roster_team"]:
                counts[p["roster_team"]] += 1
        best = max(sorted(counts), key=counts.get) if counts else None
        label = "Team A" if slot == 1 else "Team B"
        name, fell = safe_or_fallback([best], label, generator, set(team_names.values()))
        team_names[key] = name
        if fell:
            fallbacks.append(key)

    order = sorted(players, key=lambda pid: (players[pid]["slot"], pid))
    taken: dict[str, set[str]] = {k: set() for k in TEAM_KEYS}
    names: dict[int, str] = {}
    for index, pid in enumerate(order, start=1):
        p = players[pid]
        key = SLOT_KEY[p["slot"]]
        name, fell = safe_or_fallback(
            [p["roster_name"], p["game_name"]], f"Player {index}", generator, taken[key])
        taken[key].add(name)
        names[pid] = name
        if fell:
            fallbacks.append(f"player {index}")

    box = {pid: defaultdict(int) for pid in players}
    for r in rows.get("stats", []):
        pid = _n(r["player_id"])
        if pid in box:
            for src, dst in (("kills", "kills"), ("deaths", "deaths"),
                             ("headshots", "headshots"), ("team_kills", "team_kills"),
                             ("suicides", "suicides"), ("damage", "damage_dealt")):
                box[pid][dst] += _n(r[src])

    weapons: dict[tuple[int, str], dict] = {}
    for r in rows.get("statsme", []):
        pid = _n(r["player_id"])
        if pid not in box:
            continue
        box[pid]["shots"] += _n(r["shots"])
        box[pid]["hits"] += _n(r["hits"])
        w = weapons.setdefault((pid, str(r["weapon"])), defaultdict(int))
        for metric, src in (("kills", "kills"), ("headshots", "headshots"),
                            ("damage_dealt", "damage"), ("shots", "shots"),
                            ("hits", "hits")):
            w[metric] += _n(r[src])
    groups: dict[tuple[int, str], dict] = {}
    for r in rows.get("statsme2", []):
        key = (_n(r["player_id"]), str(r["weapon"]))
        if key in weapons:
            groups[key] = {g: _n(r[g]) for g in HIT_GROUPS}
    # No "recorded" rows at all reads as neither recorded, never as zero of each.
    recorded = {str(r.get("code")) for r in rows.get("recorded", [])}
    unrecorded = [m for m, code in SPARSE.items() if code not in recorded]
    for name, metric in (("captures", "capture_credits"), ("assists", "assists"),
                         ("breaks", "cap_breaks")):
        for r in rows.get(name, []):
            pid = _n(r["player_id"])
            if pid in box:
                box[pid][metric] += _n(r["n"])

    slot_of = {pid: p["slot"] for pid, p in players.items()}
    sides = infer_sides(rows.get("statsme", []), slot_of, halves)

    duels: dict[tuple[int, int], list[int]] = {}
    for r in rows.get("frags", []):
        k, v = _n(r["killer_id"]), _n(r["victim_id"])
        if k in names and v in names and k != v:
            cell = duels.setdefault((k, v), [0, 0])
            cell[0] += _n(r["n"])
            cell[1] += _n(r["hs"])
    for r in rows.get("teamkills", []):
        k, v = _n(r["killer_id"]), _n(r["victim_id"])
        if k in names and v in names and k != v:
            duels.setdefault((k, v), [0, 0])[0] += _n(r["n"])

    team_of = {pid: SLOT_KEY[p["slot"]] for pid, p in players.items()}
    analytics = {
        "schema_version": 3,
        "match_id": match_id,
        "match": {
            "match_id": match_id,
            "map_name": map_name,
            "halves_played": len(halves),
            "duration_seconds": sum(_n(r.get("secs")) for r in rows["halves"]),
            "is_test_match": 0,
            "public_teams": [
                {"team_key": key, "display_name": team_names[key],
                 "side_by_half": [{"half": h, "side": sides[(h, slot)]} for h in halves]}
                for slot, key in SLOT_KEY.items()
            ],
        },
        # No match-gated damage-received source exists, so the box score is WARN.
        "quality": {"status": "WARN"},
        "teams": [{"public_team_key": key} for key in TEAM_KEYS],
        "players": [
            {"player_name_at_match": names[pid], "public_team_key": team_of[pid],
             **{m: box[pid][m] for m in (
                 "kills", "deaths", "assists", "headshots", "team_kills", "suicides",
                 "damage_dealt", "capture_credits", "cap_breaks", "shots", "hits")},
             **{m: None for m in unrecorded},
             "damage_taken": None}
            for pid in order
        ],
        "weapons": [
            {"player_name_at_match": names[pid], "public_team_key": team_of[pid],
             "weapon": weapon, **dict(w), "hit_groups": groups.get((pid, weapon))}
            for (pid, weapon), w in weapons.items() if w["shots"] or w["kills"]
        ],
        "duels": [
            {"killer_name_at_match": names[k], "killer_team_key": team_of[k],
             "victim_name_at_match": names[v], "victim_team_key": team_of[v],
             "kills": n, "headshots": hs}
            for (k, v), (n, hs) in duels.items() if n
        ],
    }
    summary = {"match_id": match_id, "map": map_name, "teams": team_names,
               "players": len(players), "fallback_names": fallbacks,
               "unrecorded": unrecorded}
    return analytics, summary


def empty_timeline(match_id: str, halves_played: int) -> dict:
    """The generator requires both documents; the LAN report carries neither."""
    return {
        "schema_version": 1, "match_id": match_id, "halves_played": halves_played,
        "bin_seconds": 60, "teams": list(TEAM_KEYS),
        "momentum_sign": {"positive_team": "team_a", "negative_team": "team_b"},
        "halves": [],
    }


def empty_momentum(match_id: str, halves_played: int) -> dict:
    return {"schema_version": 1, "match_id": match_id,
            "halves_played": halves_played, "episodes": []}


def build_report(match_id: str, rows: dict[str, list[dict]], roster: dict[str, dict],
                 generator: ModuleType) -> tuple[dict, dict]:
    """The validated public report for one match, and its batch summary."""
    analytics, summary = build_analytics(match_id, rows, roster, generator)
    halves = analytics["match"]["halves_played"]
    documents = generator.build_bundle_documents(
        analytics, None, None, empty_timeline(match_id, halves),
        empty_momentum(match_id, halves),
    )
    return documents["public-report.json"], summary
