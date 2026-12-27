#!/usr/bin/env python3
"""Nightly match-report batch: one run per day, after that day's last match.

    python tools/build_lan_reports.py build   --day 2027-07-31 [--dry-run] [--rerun]
                                              [--exclude MATCH] [--include MATCH]
    python tools/build_lan_reports.py release --day 2027-07-31 --by <staff name>
    python tools/build_lan_reports.py withdraw --day 2027-07-31
    python tools/build_lan_reports.py status

`build` reads the day's matches from hlstatsx_lan (read-only, LAN_STATS_DB_*),
runs each through scripts/build_public_report_v1.py, and replaces that day's
rows in ktp_lan. The new reports are visible to staff only. `release` is the
staff sign-off that lets the public see them, once stats_published is on.

Only official `.ktp` and `.ktpOT` matches get a report. Any other match of the day is held
and listed, and is built only once someone names it with --include. A match
with a half that never ended is held the same way, and --exclude holds any
match by hand, so one bad match never stops the night. Both flags are
remembered for later runs. Held matches show under `status` and, to staff,
on /reports/.

It refuses to run while any match is live, so generation never competes with
play on the box; a crashed half that still looks live is cleared by excluding
its match. There is no per-match mode on purpose.

Runbook: docs/runbooks/LAN_MATCH_REPORTS.md."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, identity, match_reports, report_build  # noqa: E402
from app.config import settings  # noqa: E402

# A half with no end time that started this recently is a game in progress.
LIVE_WINDOW_HOURS = 6

# KTPMatchHandler's official types, `.ktp` (0) and `.ktpOT` (4), as the league's
# scripts/report_scope.py. Named, never "not a scrim": the column is nullable,
# and an exclusion list would let an untyped match through.
OFFICIAL_MATCH_TYPES = (0, 4)

HELD_EXCLUDED = "excluded"
HELD_TYPE = "match_type"
HELD_UNFINISHED = "unfinished"


class Refused(RuntimeError):
    """The batch must not run now; nothing was written."""


def stats_connect():
    import pymysql
    import pymysql.cursors
    conn = pymysql.connect(
        host=os.getenv("LAN_STATS_DB_HOST", "127.0.0.1"),
        port=int(os.getenv("LAN_STATS_DB_PORT", "3306")),
        user=os.getenv("LAN_STATS_DB_USER", ""),
        password=os.getenv("LAN_STATS_DB_PASSWORD", ""),
        database=os.getenv("LAN_STATS_DB_NAME", "hlstatsx_lan"),
        charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor, autocommit=True,
    )
    with conn.cursor() as cur:
        cur.execute("SET SESSION max_execution_time=10000")
        cur.execute("SET SESSION TRANSACTION READ ONLY")
    return conn


class StatsSource:
    """The read side of hlstatsx_lan. Every statement is a SELECT."""

    def __init__(self, conn):
        self.conn = conn
        self._recorded = None

    def _all(self, sql: str, params=()) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def now(self) -> dt.datetime:
        return self._all("SELECT NOW() AS now")[0]["now"]

    def live_matches(self) -> list[str]:
        rows = self._all(
            "SELECT DISTINCT match_id FROM ktp_matches WHERE end_time IS NULL "
            "AND start_time >= NOW() - INTERVAL %s HOUR ORDER BY match_id",
            (LIVE_WINDOW_HOURS,))
        return [r["match_id"] for r in rows]

    def day_matches(self, day: dt.date) -> list[dict]:
        official = ", ".join(str(int(t)) for t in OFFICIAL_MATCH_TYPES)
        return self._all(
            "SELECT match_id, MIN(start_time) AS started, "
            "SUM(end_time IS NULL) AS open_halves, "
            f"SUM(match_type IN ({official})) AS official_halves, "
            "GROUP_CONCAT(DISTINCT match_type ORDER BY match_type) AS match_types "
            "FROM ktp_matches "
            "WHERE half > 0 AND start_time >= %s AND start_time < %s "
            "GROUP BY match_id ORDER BY started",
            (day, day + dt.timedelta(days=1)))

    def match_rows(self, match_id: str) -> dict[str, list[dict]]:
        if self._recorded is None:
            self._recorded = self._all(report_build.RECORDED_ACTIONS)
        rows = {name: self._all(sql, (match_id,))
                for name, sql in report_build.QUERIES.items()}
        rows["recorded"] = self._recorded
        return rows


def roster(edition: str) -> dict[str, dict]:
    """Alternate SteamIDs included, so a match played on one credits the
    registered player."""
    return {k: {"name": v["name"], "team": v["team"]}
            for k, v in identity.steam_map(edition).items()}


def roster_ids(edition: str) -> dict[tuple, int]:
    """{(team, alias): roster row id}. An alias two players on one team share
    names neither of them, so it is left out rather than guessed."""
    seen: dict[tuple, set] = {}
    for v in identity.steam_map(edition).values():
        seen.setdefault((v["team"], v["name"]), set()).add(v["player_id"])
    return {k: next(iter(ids)) for k, ids in seen.items() if len(ids) == 1}


def _team_key(name) -> str:
    return unicodedata.normalize("NFKC", str(name or "")).strip().casefold()


def fixtures(edition: str) -> dict:
    """This edition's teams by name, its group and playoff rows and its result
    log, so each report can be tied to the game it was."""
    by_name: dict[str, set] = {}
    for t in db.query_all("SELECT id, name FROM lan_teams WHERE edition=%s", (edition,)) or []:
        by_name.setdefault(_team_key(t["name"]), set()).add(t["id"])
    results: dict[tuple, list] = {}
    for e in db.query_all(
            "SELECT scope, ref, action, prev_status, new_status, created_at FROM lan_result_audit "
            "WHERE edition=%s ORDER BY id", (edition,)) or []:
        results.setdefault((e["scope"], str(e["ref"])), []).append(e)
    return {
        "teams": {k: next(iter(ids)) for k, ids in by_name.items() if len(ids) == 1},
        "schedule": db.query_all(
            "SELECT id, round, team_a_id, team_b_id, status, reported_at FROM lan_schedule "
            "WHERE edition=%s", (edition,)) or [],
        "bracket": db.query_all(
            "SELECT id, mkey, bracket, stage, slot, team_a_id, team_b_id, status FROM lan_bracket "
            "WHERE edition=%s AND team_a_id IS NOT NULL AND team_b_id IS NOT NULL",
            (edition,)) or [],
        "results": results,
    }


def _became_final(entries: list[dict]) -> list[dt.datetime]:
    """When a game went from open to final, from its result log in order. More than
    one time means the result was taken back and entered again."""
    out = []
    for e in entries:
        if e["action"] == "reset":   # other teams played what came before
            out = []
        elif e["new_status"] == "final" and e["prev_status"] != "final":
            out.append(e["created_at"])
    return out


def _finals(kind: str, row: dict, games: list, fx: dict) -> list[dt.datetime]:
    """The times one of the pair's games was made final, on the stats clock."""
    log = fx.get("results", {})
    times = _became_final(log.get((kind, str(row["mkey"] if kind == "bracket" else row["id"])), []))
    if kind == "schedule":
        if not times and row.get("reported_at"):
            times = [row["reported_at"]]
        # The bracket is drawn from final group results, so a group result entered
        # once their series was under way is a correction, not when it was played.
        began = [e["created_at"] for k, r in games if k == "bracket"
                 for e in log.get(("bracket", str(r["mkey"])), []) if e["new_status"] in ("live", "final")]
        times = [x for x in times if not began or x < min(began)] or times
    return [x + fx.get("shift", dt.timedelta(0)) for x in times]


def link(team_names: dict, started: dt.datetime | None, fx: dict) -> tuple[tuple[str, dict] | None, str | None]:
    """(game, why not): the ("schedule" | "bracket", row) this match was, or None.

    A pair that met once is that game. A pair that met more than once is told
    apart by the clock: their second game cannot start until the first is final,
    so a match belongs to the first game that was made final after it started.
    `why not` is set only when the pair met more than once and that fails."""
    ids = [fx["teams"].get(_team_key(team_names.get(k))) for k in ("team_a", "team_b")]
    if None in ids or ids[0] == ids[1]:
        return None, None
    pair = frozenset(ids)
    games = [(kind, r) for kind in ("schedule", "bracket") for r in fx[kind]
             if frozenset((r["team_a_id"], r["team_b_id"])) == pair]
    if len(games) < 2:
        return (games[0] if games else None), None
    met = f"these teams met {len(games)} times ({', '.join(link_label(g) for g in games)})"
    if started is None:
        return None, f"{met} and the match has no start time"
    timed = [(g, _finals(*g, games, fx)) for g in games]
    done = sorted((x for x in timed if x[1]), key=lambda x: x[1][-1])
    for game, times in done:
        if started < times[0]:
            return game, None
        if started <= times[-1]:
            return None, f"{met}; the result of {link_label(game)} was entered more than once around this match"
    still_open = [g for g, times in timed if not times]
    if len(still_open) == 1:
        return still_open[0], None
    if still_open:
        return None, f"{met} and more than one of those has no result yet"
    return None, f"{met} and it started after all of them had a result"


def link_label(found) -> str:
    if found is None:
        return "no schedule or bracket row"
    kind, r = found
    if kind == "schedule":
        return f"group round {r['round']}"
    return f"{r['bracket']} {r['stage']}{r['slot']}"


def clock_shift(source) -> dt.timedelta:
    """Stats database clock minus this site's, to the minute: a match's start is
    read from one and its result from the other."""
    ours = db.query_one("SELECT NOW() AS now")["now"]
    return dt.timedelta(minutes=round((source.now() - ours).total_seconds() / 60))


def staff_scope(edition: str) -> tuple[set, set]:
    """(held, included): what staff decided on earlier runs."""
    rows = db.query_all(
        "SELECT match_key, decision FROM lan_report_scope WHERE edition=%s AND by_staff=1",
        (edition,)) or []
    return ({r["match_key"] for r in rows if r["decision"] == "hold"},
            {r["match_key"] for r in rows if r["decision"] == "include"})


def plan_batch(source, day: dt.date, held=frozenset(), included=frozenset()) -> tuple[list, list]:
    """(match ids to build, held matches with why), or Refused. Read-only.
    The ids are (match id, is official, start): an included match builds without
    being official."""
    live = [m for m in source.live_matches() if m not in held]
    if live:
        raise Refused(f"still live: {', '.join(live)}; run after the last match ends. "
                      "If one of these crashed and will never finish, hold it with --exclude")
    matches = source.day_matches(day)
    if not matches:
        raise Refused(f"no matches recorded on {day}")
    build, holds = [], []
    for m in matches:
        key = m["match_id"]
        if key in held:
            holds.append({"match_key": key, "reason": HELD_EXCLUDED,
                          "detail": "held by staff; --include releases it"})
        elif not int(m.get("official_halves") or 0) and key not in included:
            types = m.get("match_types")
            holds.append({"match_key": key, "reason": HELD_TYPE,
                          "detail": f"not an official .ktp/.ktpOT match (type {types if types is not None else 'unset'}); "
                                    "--include builds it"})
        elif int(m["open_halves"] or 0):
            holds.append({"match_key": key, "reason": HELD_UNFINISHED,
                          "detail": "a half has no end time"})
        else:
            build.append((key, bool(int(m.get("official_halves") or 0)), m.get("started")))
    return build, holds


def build_day(source, day: dt.date, edition: str, generator, roster_map,
              held=frozenset(), included=frozenset(), ids_by_name=None, fx=None) -> dict:
    """Every report for the day, built in memory. A match that cannot be built
    is listed under `failed`, one left out on purpose under `held`, and the
    rest still build."""
    reports, failed, summaries = [], [], []
    ids, holds = plan_batch(source, day, held, included)
    for match_id, official, started in ids:
        try:
            report, summary = report_build.build_report(
                match_id, source.match_rows(match_id), roster_map, generator)
        except (report_build.MatchShapeError, generator.PublicContractError) as exc:
            failed.append({"match_key": match_id, "reason": str(exc)[:200]})
            continue
        fell = set(summary["fallback_names"])
        payload = json.dumps(report, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"))
        teams = {t["team_key"]: t["display_name"] for t in report["teams"]}
        # A side that fell back to "Team A" names no team, whatever it is called.
        found, why = link({k: v for k, v in teams.items() if k not in fell}, started,
                          fx or {"teams": {}, "schedule": [], "bracket": []})
        summary["link"] = link_label(found) + (f": {why}" if why else "")
        reports.append({
            "match_key": match_id, "edition": edition, "day": day,
            "map_name": report["match"]["map_name"],
            "team_a": teams["team_a"], "team_b": teams["team_b"],
            "contract_version": report["contract_version"],
            "payload": payload,
            "payload_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            "official": 1 if official else 0,
            # Private, beside the report and never in it: the report is names only.
            "player_ids": json.dumps({
                p["name"]: (ids_by_name or {})[(teams[p["team_key"]], p["name"])]
                for p in report["players"]
                if (teams[p["team_key"]], p["name"]) in (ids_by_name or {})}, sort_keys=True),
            "schedule_id": found[1]["id"] if found and found[0] == "schedule" else None,
            "bracket_id": found[1]["id"] if found and found[0] == "bracket" else None,
            "fallback_names": json.dumps(summary["fallback_names"]),
            "unlinked": why,
        })
        summaries.append(summary)
    return {"reports": reports, "failed": failed, "summaries": summaries, "held": holds}


def existing_batch(edition: str, day: dt.date) -> dict | None:
    return db.query_one(
        "SELECT edition, day, released_at FROM lan_report_batches "
        "WHERE edition=%s AND day=%s", (edition, day))


_SCOPE_UPSERT = (
    "INSERT INTO lan_report_scope (edition, match_key, by_staff, day, decision, reason, detail) "
    "VALUES (%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE day=VALUES(day), "
    "decision=VALUES(decision), reason=VALUES(reason), detail=VALUES(detail)")


def scope_statements(edition: str, day: dt.date, built: dict, exclude=(), include=()) -> list:
    """This run's staff decisions, then the day's own notes rewritten: what it held,
    and each report whose teams met more than once that it could not tie to a game."""
    out = [(_SCOPE_UPSERT, (edition, key, 1, day, "hold", HELD_EXCLUDED, "--exclude"))
           for key in sorted(exclude)]
    out += [(_SCOPE_UPSERT, (edition, key, 1, day, "include", "included", "--include"))
            for key in sorted(include)]
    out.append(("DELETE FROM lan_report_scope WHERE edition=%s AND day=%s AND by_staff=0",
                (edition, day)))
    out += [(_SCOPE_UPSERT, (edition, h["match_key"], 0, day, "hold", h["reason"], h["detail"]))
            for h in built.get("held", []) if h["reason"] != HELD_EXCLUDED]
    out += [(_SCOPE_UPSERT, (edition, r["match_key"], 0, day, match_reports.UNLINKED, "met_twice",
                             r["unlinked"][:200]))
            for r in built["reports"] if r.get("unlinked")]
    return out


def write_day(edition: str, day: dt.date, built: dict, exclude=(), include=()) -> None:
    """Replace the day in one transaction. Rerunning a batch leaves it unreleased
    again, because staff have not looked at the new numbers."""
    statements = [
        ("INSERT INTO lan_report_batches (edition, day, matches, failed, built_at, "
         "released_at, released_by) VALUES (%s,%s,%s,%s,CURRENT_TIMESTAMP,NULL,NULL) "
         "ON DUPLICATE KEY UPDATE matches=VALUES(matches), failed=VALUES(failed), "
         "built_at=CURRENT_TIMESTAMP, released_at=NULL, released_by=NULL",
         (edition, day, len(built["reports"]), json.dumps(built["failed"]))),
        ("DELETE FROM lan_match_reports WHERE edition=%s AND day=%s", (edition, day)),
    ]
    for r in built["reports"]:
        statements.append((
            "INSERT INTO lan_match_reports (match_key, edition, day, map_name, team_a, "
            "team_b, contract_version, payload, payload_sha256, official, player_ids, "
            "schedule_id, bracket_id, fallback_names) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
            "edition=VALUES(edition), day=VALUES(day), map_name=VALUES(map_name), "
            "team_a=VALUES(team_a), team_b=VALUES(team_b), "
            "contract_version=VALUES(contract_version), payload=VALUES(payload), "
            "payload_sha256=VALUES(payload_sha256), official=VALUES(official), "
            "player_ids=VALUES(player_ids), schedule_id=VALUES(schedule_id), "
            "bracket_id=VALUES(bracket_id), fallback_names=VALUES(fallback_names), "
            "built_at=CURRENT_TIMESTAMP",
            (r["match_key"], r["edition"], r["day"], r["map_name"], r["team_a"],
             r["team_b"], r["contract_version"], r["payload"], r["payload_sha256"],
             r["official"], r["player_ids"], r["schedule_id"], r["bracket_id"],
             r["fallback_names"])))
    statements += scope_statements(edition, day, built, exclude, include)
    db.execute_all(statements)


def run_build(source, day: dt.date, edition: str, *, rerun: bool, dry_run: bool,
              generator=None, exclude=(), include=()) -> dict:
    exclude, include = set(exclude), set(include)
    if exclude & include:
        raise Refused(f"both --exclude and --include name {', '.join(sorted(exclude & include))}")
    prior = existing_batch(edition, day)
    if prior and not rerun:
        raise Refused(f"{day} already has a batch; pass --rerun to rebuild it "
                      "(it goes back to staff preview until released again)")
    generator = generator or report_build.load_generator()
    was_held, was_included = staff_scope(edition)
    # This run's flags win over what an earlier run remembered.
    held = (was_held - include) | exclude
    included = (was_included - exclude) | include
    built = build_day(source, day, edition, generator, roster(edition), held, included,
                      roster_ids(edition), {**fixtures(edition), "shift": clock_shift(source)})
    if not built["reports"] and not built["held"]:
        raise Refused(f"no report could be built for {day}: {built['failed']}")
    if not dry_run:
        write_day(edition, day, built, exclude, include)
    return built


def held_matches(edition: str) -> list[dict]:
    return db.query_all(
        "SELECT match_key, day, reason, detail, by_staff FROM lan_report_scope "
        "WHERE edition=%s AND decision='hold' ORDER BY day, match_key", (edition,)) or []


def release(edition: str, day: dt.date, by: str) -> None:
    by = (by or "").strip()[:64]
    if not by:
        raise Refused("--by is required: say who checked the batch")
    if not existing_batch(edition, day):
        raise Refused(f"no batch for {day}")
    db.execute("UPDATE lan_report_batches SET released_at=CURRENT_TIMESTAMP, "
               "released_by=%s WHERE edition=%s AND day=%s", (by, edition, day))


def withdraw(edition: str, day: dt.date) -> None:
    if not existing_batch(edition, day):
        raise Refused(f"no batch for {day}")
    db.execute("UPDATE lan_report_batches SET released_at=NULL, released_by=NULL "
               "WHERE edition=%s AND day=%s", (edition, day))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("build", "release", "withdraw", "status"))
    parser.add_argument("--day", type=dt.date.fromisoformat)
    parser.add_argument("--edition", default=settings.edition)
    parser.add_argument("--by", default="")
    parser.add_argument("--rerun", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--exclude", action="append", default=[], metavar="MATCH",
                        help="hold this match out of the batch; remembered, repeatable")
    parser.add_argument("--include", action="append", default=[], metavar="MATCH",
                        help="build this match although it is not an official .ktp/.ktpOT match, "
                             "or release one held earlier; remembered, repeatable")
    args = parser.parse_args(argv)
    if args.action != "status" and not args.day:
        parser.error("--day is required")
    try:
        if args.action == "build":
            built = run_build(StatsSource(stats_connect()), args.day, args.edition,
                              rerun=args.rerun, dry_run=args.dry_run,
                              exclude=args.exclude, include=args.include)
            verb = "would write" if args.dry_run else "wrote"
            print(f"{verb} {len(built['reports'])} report(s) for {args.edition} {args.day}; "
                  "staff preview only until released")
            for s in built["summaries"]:
                note = f" (fallback names: {', '.join(s['fallback_names'])})" \
                    if s["fallback_names"] else ""
                if s.get("unrecorded"):
                    note += f" (not recorded by the stats database: {', '.join(s['unrecorded'])})"
                print(f"  {s['match_id']} {s['map']}: {s['teams']['team_a']} vs "
                      f"{s['teams']['team_b']}{note}")
                print(f"    -> {s.get('link', 'no schedule or bracket row')}")
            for f in built["failed"]:
                print(f"  FAILED {f['match_key']}: {f['reason']}")
            for h in built["held"]:
                print(f"  HELD {h['match_key']}: {h['detail']}")
            return 1 if built["failed"] else 0
        if args.action == "release":
            release(args.edition, args.day, args.by)
            print(f"released {args.edition} {args.day}")
        elif args.action == "withdraw":
            withdraw(args.edition, args.day)
            print(f"withdrew {args.edition} {args.day}")
        else:
            for b in db.query_all(
                    "SELECT day, matches, failed, built_at, released_at, released_by "
                    "FROM lan_report_batches WHERE edition=%s ORDER BY day",
                    (args.edition,)):
                state = f"released by {b['released_by']}" if b["released_at"] else "preview"
                print(f"{b['day']}  {b['matches']} report(s)  {state}")
                for f in match_reports.failed_list(b.get("failed")):
                    print(f"FAILED {b['day']}  {f['match_key']}: {f['reason'] or 'no reason recorded'}")
            for h in held_matches(args.edition):
                who = "staff" if h["by_staff"] else "batch"
                print(f"HELD {h['day']}  {h['match_key']}  {h['reason']} ({who}): {h['detail']}")
    except Refused as exc:
        print(f"refused: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
