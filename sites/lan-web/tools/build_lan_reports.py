#!/usr/bin/env python3
"""Nightly match-report batch: one run per day, after that day's last match.

    python tools/build_lan_reports.py build   --day 2027-07-31 [--dry-run] [--rerun]
    python tools/build_lan_reports.py release --day 2027-07-31 --by <staff name>
    python tools/build_lan_reports.py withdraw --day 2027-07-31
    python tools/build_lan_reports.py status

`build` reads the day's matches from hlstatsx_lan (read-only, LAN_STATS_DB_*),
runs each through scripts/build_public_report_v1.py, and replaces that day's
rows in ktp_lan. The new reports are visible to staff only. `release` is the
staff sign-off that lets the public see them, once stats_published is on.

It refuses to run while any match is live, or while one of the day's matches
has an unfinished half, so generation never competes with play on the box.
There is no per-match mode on purpose.

Runbook: docs/runbooks/LAN_MATCH_REPORTS.md."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, report_build  # noqa: E402
from app.config import settings  # noqa: E402

# A half with no end time that started this recently is a game in progress.
LIVE_WINDOW_HOURS = 6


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

    def _all(self, sql: str, params=()) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def live_halves(self) -> int:
        row = self._all(
            "SELECT COUNT(*) AS n FROM ktp_matches WHERE end_time IS NULL "
            "AND start_time >= NOW() - INTERVAL %s HOUR", (LIVE_WINDOW_HOURS,))
        return int(row[0]["n"])

    def day_matches(self, day: dt.date) -> list[dict]:
        return self._all(
            "SELECT match_id, MIN(start_time) AS started, "
            "SUM(end_time IS NULL) AS open_halves FROM ktp_matches "
            "WHERE half > 0 AND start_time >= %s AND start_time < %s "
            "GROUP BY match_id ORDER BY started",
            (day, day + dt.timedelta(days=1)))

    def match_rows(self, match_id: str) -> dict[str, list[dict]]:
        return {name: self._all(sql, (match_id,))
                for name, sql in report_build.QUERIES.items()}


def roster(edition: str) -> dict[str, dict]:
    rows = db.query_all(
        "SELECT p.steam_id, p.display_name, t.name AS team FROM lan_players p "
        "JOIN lan_teams t ON t.id = p.team_id WHERE p.edition=%s AND t.edition=%s "
        "AND p.steam_id IS NOT NULL AND p.steam_id <> ''", (edition, edition))
    return {report_build.canonical_steam(r["steam_id"]): {
        "name": r["display_name"], "team": r["team"]} for r in rows}


def plan_batch(source, day: dt.date) -> list[str]:
    """The day's match ids, or Refused. Read-only."""
    live = source.live_halves()
    if live:
        raise Refused(f"{live} half/halves still live; run after the last match ends")
    matches = source.day_matches(day)
    if not matches:
        raise Refused(f"no matches recorded on {day}")
    unfinished = [m["match_id"] for m in matches if int(m["open_halves"] or 0)]
    if unfinished:
        raise Refused(f"unfinished on {day}: {', '.join(unfinished)}")
    return [m["match_id"] for m in matches]


def build_day(source, day: dt.date, edition: str, generator, roster_map) -> dict:
    """Every report for the day, built in memory. A match that cannot be built
    is listed under `failed` and the rest still build."""
    reports, failed, summaries = [], [], []
    for match_id in plan_batch(source, day):
        try:
            report, summary = report_build.build_report(
                match_id, source.match_rows(match_id), roster_map, generator)
        except (report_build.MatchShapeError, generator.PublicContractError) as exc:
            failed.append({"match_key": match_id, "reason": str(exc)[:200]})
            continue
        payload = json.dumps(report, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"))
        teams = {t["team_key"]: t["display_name"] for t in report["teams"]}
        reports.append({
            "match_key": match_id, "edition": edition, "day": day,
            "map_name": report["match"]["map_name"],
            "team_a": teams["team_a"], "team_b": teams["team_b"],
            "contract_version": report["contract_version"],
            "payload": payload,
            "payload_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        })
        summaries.append(summary)
    return {"reports": reports, "failed": failed, "summaries": summaries}


def existing_batch(edition: str, day: dt.date) -> dict | None:
    return db.query_one(
        "SELECT edition, day, released_at FROM lan_report_batches "
        "WHERE edition=%s AND day=%s", (edition, day))


def write_day(edition: str, day: dt.date, built: dict) -> None:
    """Replace the day in one transaction. Rerunning a batch leaves it unreleased
    again, because staff have not looked at the new numbers."""
    statements = [
        ("INSERT INTO lan_report_batches (edition, day, matches, failed, built_at, "
         "released_at, released_by) VALUES (%s,%s,%s,%s,CURRENT_TIMESTAMP,NULL,NULL) "
         "ON DUPLICATE KEY UPDATE matches=VALUES(matches), failed=VALUES(failed), "
         "built_at=CURRENT_TIMESTAMP, released_at=NULL, released_by=NULL",
         (edition, day, len(built["reports"]),
          json.dumps([f["match_key"] for f in built["failed"]]))),
        ("DELETE FROM lan_match_reports WHERE edition=%s AND day=%s", (edition, day)),
    ]
    for r in built["reports"]:
        statements.append((
            "INSERT INTO lan_match_reports (match_key, edition, day, map_name, team_a, "
            "team_b, contract_version, payload, payload_sha256) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
            "edition=VALUES(edition), day=VALUES(day), map_name=VALUES(map_name), "
            "team_a=VALUES(team_a), team_b=VALUES(team_b), "
            "contract_version=VALUES(contract_version), payload=VALUES(payload), "
            "payload_sha256=VALUES(payload_sha256), built_at=CURRENT_TIMESTAMP",
            (r["match_key"], r["edition"], r["day"], r["map_name"], r["team_a"],
             r["team_b"], r["contract_version"], r["payload"], r["payload_sha256"])))
    db.execute_all(statements)


def run_build(source, day: dt.date, edition: str, *, rerun: bool, dry_run: bool,
              generator=None) -> dict:
    prior = existing_batch(edition, day)
    if prior and not rerun:
        raise Refused(f"{day} already has a batch; pass --rerun to rebuild it "
                      "(it goes back to staff preview until released again)")
    generator = generator or report_build.load_generator()
    built = build_day(source, day, edition, generator, roster(edition))
    if not built["reports"]:
        raise Refused(f"no report could be built for {day}: {built['failed']}")
    if not dry_run:
        write_day(edition, day, built)
    return built


def release(edition: str, day: dt.date, by: str) -> None:
    by = (by or "").strip()[:64]
    if not by:
        raise Refused("--by is required: say who checked the batch")
    if not existing_batch(edition, day):
        raise Refused(f"no batch for {day}")
    db.execute("UPDATE lan_report_batches SET released_at=CURRENT_TIMESTAMP, "
               "released_by=%s WHERE edition=%s AND day=%s", (by, edition, day))


def withdraw(edition: str, day: dt.date) -> None:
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
    args = parser.parse_args(argv)
    if args.action != "status" and not args.day:
        parser.error("--day is required")
    try:
        if args.action == "build":
            built = run_build(StatsSource(stats_connect()), args.day, args.edition,
                              rerun=args.rerun, dry_run=args.dry_run)
            verb = "would write" if args.dry_run else "wrote"
            print(f"{verb} {len(built['reports'])} report(s) for {args.edition} {args.day}; "
                  "staff preview only until released")
            for s in built["summaries"]:
                note = f" (fallback names: {', '.join(s['fallback_names'])})" \
                    if s["fallback_names"] else ""
                print(f"  {s['match_id']} {s['map']}: {s['teams']['team_a']} vs "
                      f"{s['teams']['team_b']}{note}")
            for f in built["failed"]:
                print(f"  FAILED {f['match_key']}: {f['reason']}")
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
    except Refused as exc:
        print(f"refused: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
