#!/usr/bin/env python3
"""Load per-match scoreboards into ktp_lan, from a JSON the stats build emits.

    python tools/load_match_scoreboard.py match-scoreboard.json [--dry-run] [--edition NAME]

The file's edition decides who may see its scoreboards, so a file for any
edition but the running one (LAN_EDITION) is refused unless --edition names
it again to confirm.

Why a file rather than a query: the stats live in hlstatsx_lan on the data
server and lan-web connects as ktp_lan with no privilege there, so the endpoint
cannot reach them. The build already reads that database over SSH; this takes
what it shaped and writes it where lan-web can read it. Same split the award
tables live with, and the reason is the same one recorded in build_awards.py —
writing lan-web's tables next to the stats is how lan_stats_publication ended
up unreadable by the app meant to read it.

Input, written by the build:

    {"edition": "philly-2026",
     "matches": [
       {"match_key": "1785715972-KTP1", "day": "08-02", "map": "railroad2",
        "teams": ["icyHOT", "North Atlantic Treaty Org"], "closed": false,
        "players": [
          {"steam_id": "0:10230748", "name": "hildebrand", "team": "icyHOT",
           "half": 1, "kills": 20, "deaths": 11, "headshots": 4, "damage": 3110,
           "flags": 2, "assists": 3, "best_streak": 5}]}]}

One row per player per half. Sources are the operator's rule, not this script's
choice — HLStatsX first, HUD only where HLStatsX has no equivalent:

    kills, deaths, headshots, damage   ktp_match_stats, halves 1 and 2
    flags                              hlstats_Events_PlayerActions (337, 338)
    best_streak                        hlstats_Events_Frags, rebuilt from kills
    assists                            hud_player_stats — nothing else has them

⚠️ HALF 0 IS THE MATCH TOTAL. Emitting it doubles every figure the endpoint
sums, so it is refused here and the table's CHECK refuses it again.

Delete-then-insert per match, so a reload is a full replacement and a player
dropped from the build does not linger.

The scoreboard is frozen at the editions it already holds. Later editions get
their per-match numbers from the match reports (lan_report_batches /
lan_match_reports, /reports/), which take assists from a different source, so a
second store for the same edition would publish two totals for one match. An
edition with a report batch, or with no scoreboard yet, is refused.
See docs/runbooks/LAN_MATCH_STAT_STORES.md."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.config import settings  # noqa: E402

COUNTERS = ("kills", "deaths", "headshots", "damage", "flags", "assists",
            "best_streak")


def _int(v) -> int:
    return int(v or 0)


def rows_of(m: dict) -> list[tuple]:
    """One match's player-half rows, or ValueError naming what is wrong.

    Validated before anything is written: a half the table would refuse, or a
    team the match does not field, is a build defect and a partial load would
    leave the board quietly wrong rather than visibly missing."""
    key = m["match_key"]
    teams = list(m.get("teams") or [])
    out = []
    for p in m.get("players") or []:
        half = _int(p.get("half"))
        if half not in (1, 2):
            raise ValueError(f"{key}: half {half!r} — halves 1 and 2 only, "
                             "half 0 is the match total")
        team = str(p.get("team") or "")
        if teams and team not in teams:
            raise ValueError(f"{key}: player on {team!r}, which is not one of {teams}")
        out.append((key, half, str(p["steam_id"]), str(p.get("name") or "")[:96],
                    team[:96], *(_int(p.get(c)) for c in COUNTERS)))
    return out


def edition_state(edition: str) -> tuple[int, int]:
    """(report batches, scoreboard matches) already stored for this edition."""
    row = db.query_one(
        "SELECT (SELECT COUNT(*) FROM lan_report_batches WHERE edition=%s) AS batches, "
        "(SELECT COUNT(*) FROM lan_matches WHERE edition=%s) AS matches",
        (edition, edition))
    return int(row["batches"]), int(row["matches"])


def check_frozen(edition: str) -> None:
    batches, matches = edition_state(edition)
    if batches:
        raise ValueError(f"{edition!r} has {batches} match-report batch(es); its per-match "
                         "stats live in /reports/, and a scoreboard beside them would "
                         "publish a second set of numbers")
    if not matches:
        raise ValueError(f"{edition!r} has no scoreboard, and the scoreboard takes no new "
                         "editions; new per-match stats go through the match reports "
                         "(tools/build_lan_reports.py)")


def load(data: dict, dry_run: bool = False, confirm_edition: str = "") -> tuple[int, int]:
    edition = data.get("edition") or ""
    if not edition:
        raise ValueError("no edition in that file")
    if edition != settings.edition and confirm_edition != edition:
        raise ValueError(f"that file is for {edition!r} and the running edition is "
                         f"{settings.edition!r}; pass --edition {edition} to load it anyway")
    matches = data.get("matches") or []
    if not matches:
        raise ValueError("no matches in that file")

    prepared = [(m, rows_of(m)) for m in matches]
    # Before the dry-run return, so a rehearsal shows the refusal the real load would hit.
    check_frozen(edition)
    if dry_run:
        return len(prepared), sum(len(r) for _, r in prepared)

    written = 0
    with db.get_conn() as conn, conn.cursor() as cur:
        for m, rows in prepared:
            teams = list(m.get("teams") or ["", ""])
            cur.execute(
                "INSERT INTO lan_matches "
                "(match_key, edition, day, map_name, team_a, team_b, closed) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
                "edition=VALUES(edition), day=VALUES(day), map_name=VALUES(map_name), "
                "team_a=VALUES(team_a), team_b=VALUES(team_b), closed=VALUES(closed)",
                (m["match_key"], edition, m.get("day"), m.get("map"),
                 teams[0], teams[1], 0 if m.get("closed") is False else 1),
            )
            cur.execute("DELETE FROM lan_match_scoreboard WHERE match_key=%s",
                        (m["match_key"],))
            for row in rows:
                cur.execute(
                    "INSERT INTO lan_match_scoreboard "
                    "(match_key, half, steam_id, player_name, team, "
                    " kills, deaths, headshots, damage, flags, assists, best_streak) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", row)
            written += len(rows)
    return len(prepared), written


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    confirm, args, i = "", [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--edition" and i + 1 < len(argv):
            confirm, i = argv[i + 1], i + 1
        elif a.startswith("--edition="):
            confirm = a.split("=", 1)[1]
        elif not a.startswith("--"):
            args.append(a)
        i += 1
    if not args:
        return print(__doc__) or 2
    dry = "--dry-run" in argv
    data = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    try:
        matches, rows = load(data, dry, confirm)
    except (KeyError, ValueError) as e:
        return print(f"refused: {e}") or 1
    print(f"{'would load' if dry else 'loaded'} {matches} matches, {rows} player-half rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
