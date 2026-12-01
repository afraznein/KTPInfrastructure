#!/usr/bin/env python3
"""Reset the LAN site to a clean slate for the real event.

Wipes all preview/test competition data AND uploaded files, while PRESERVING the
registered teams, players, and staff access. Run before real seeding.

  python tools/reset_for_event.py          # dry run — shows what it would clear
  python tools/reset_for_event.py --yes    # actually do it

Preserved: lan_teams (this edition's seeds reset to NULL), lan_players, lan_admins.
Cleared:   schedule, bracket, ballots, veto logs, stations, streams, awards +
           votes, result audit, photos, demos, the preview/announcement
           settings, the active draw, this edition's check-ins, and every file
           under the photo + demo upload dirs. The polls are closed and every
           publish switch but stats_published is turned off, so each reveal is
           a staff decision again.

stats_published is left alone: it also gates the archived editions' stats, so
turning it off here would take the past event's pages down with it.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root, for `app`

from app import db
from app.config import settings
from app.seeding import PUBLISH_FLAGS

WIPE_TABLES = [
    "lan_schedule", "lan_bracket", "lan_seed_ballots", "lan_map_skip_ballots",
    "lan_veto", "lan_stations", "lan_streams", "lan_award_votes", "lan_awards",
    "lan_result_audit", "lan_photos", "lan_demos",
]
WIPE_SETTINGS = ["playoff_seeds", "preview_banner", "final_placements",
                 "announcement", "gf_advantage", "skip_map", "playoff_team_count",
                 "active_draw"]
KEEP_FLAGS = frozenset({"stats_published"})
SWITCHES_OFF = sorted(PUBLISH_FLAGS - KEEP_FLAGS) + ["poll_open", "map_skip_poll_open"]
CHECKIN_TABLES = ["lan_players", "lan_teams"]


def _counts():
    out = {}
    for t in WIPE_TABLES:
        try:
            out[t] = db.query_one(f"SELECT COUNT(*) AS c FROM {t}")["c"]
        except Exception:
            out[t] = "—"  # table not present yet
    return out


def _switch_values():
    """Every switch the reset touches or deliberately keeps, as stored now."""
    out = {}
    for k in SWITCHES_OFF + sorted(KEEP_FLAGS):
        row = db.query_one("SELECT v FROM lan_settings WHERE k=%s", (k,))
        out[k] = row["v"] if row else "(unset)"
    return out


def _checked_in():
    out = {}
    for t in CHECKIN_TABLES:
        row = db.query_one(f"SELECT COUNT(*) AS c FROM {t} "
                           "WHERE edition=%s AND checked_in_at IS NOT NULL", (settings.edition,))
        out[t] = row["c"] if row else 0
    return out


def statements() -> list[tuple[str, tuple]]:
    """Everything after the table wipes, in the order it runs."""
    out = [("UPDATE lan_teams SET seed=NULL WHERE edition=%s", (settings.edition,))]
    ph = ",".join(["%s"] * len(WIPE_SETTINGS))
    out.append((f"DELETE FROM lan_settings WHERE k IN ({ph})", tuple(WIPE_SETTINGS)))
    for k in SWITCHES_OFF:
        out.append(("INSERT INTO lan_settings (k, v) VALUES (%s,'0') "
                    "ON DUPLICATE KEY UPDATE v='0'", (k,)))
    for t in CHECKIN_TABLES:
        out.append((f"UPDATE {t} SET checked_in_at=NULL "
                    "WHERE edition=%s AND checked_in_at IS NOT NULL", (settings.edition,)))
    return out


def _upload_files():
    files = []
    for d in (Path(settings.photo_dir), Path(settings.demo_dir)):
        if d.is_dir():
            files += [p for p in d.iterdir() if p.is_file()]
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="actually perform the reset")
    a = ap.parse_args()

    counts, files = _counts(), _upload_files()
    switches, checked_in = _switch_values(), _checked_in()
    print("Would clear:")
    for t, n in counts.items():
        print(f"  {t:<20} {n} rows")
    print(f"  settings             {', '.join(WIPE_SETTINGS)}")
    for t, n in checked_in.items():
        print(f"  check-ins            {t}: {n} ({settings.edition})")
    print(f"  upload files         {len(files)} (photos + demos)")
    print("Switches (now -> after):")
    for k, v in switches.items():
        after = v if k in KEEP_FLAGS else "0"
        note = "  kept: also gates archived editions' stats" if k in KEEP_FLAGS else ""
        print(f"  {k:<28} {v} -> {after}{note}")
    print(f"Preserved: lan_teams ({settings.edition} seeds reset to NULL), lan_players, lan_admins.")

    if not a.yes:
        print("\nDry run — re-run with --yes to perform the reset.")
        return 0

    with db.get_conn() as conn, conn.cursor() as cur:
        for t in WIPE_TABLES:
            try:
                cur.execute(f"DELETE FROM {t}")
            except Exception as e:
                print(f"  skip {t}: {e}")
        # Past editions' seeds and check-ins are history; only this event starts over.
        for sql, params in statements():
            cur.execute(sql, params)

    removed = 0
    for p in files:
        try:
            p.unlink(); removed += 1
        except Exception as e:
            print(f"  could not remove {p}: {e}")

    print(f"\nDone — cleared {len(WIPE_TABLES)} tables, reset seeds and check-ins, closed "
          f"the polls, turned the publish switches off, removed {removed} upload files.")
    print("Teams, players and staff access preserved. stats_published was not changed. "
          "Reopen the poll when ready for real ballots.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
