"""Pull the raw event stream the momentum ledger needs, from the data server.

Officials (match_type 0) and 12mans (match_type 2) that have flag events;
match_type 1 is scrims, which are not in the corpus.
S9 officials predate flag capture, so the officials count is S10-only and the
12man count grows with every night played. Rerun before each fit and read the
count off the run, never off this docstring.

Reads over ssh with the operator's read-only grants (mysql via auth_socket
inside the session -- no tunnel, no credential on this side). Writes one TSV
per table into data/events/, which is gitignored: rows carry player_id.

Usage:
    python momentum_fetch.py            # -> data/events/*.tsv
"""
from __future__ import annotations

import subprocess
from pathlib import Path

HOST = "krodssh@api.ktpdod.com"
# Only the host keys pinned in config/known_hosts.fleet are accepted. ssh splits the
# option's value on spaces, so a path with one is quoted; Git-for-Windows ssh rejects
# quotes around a path without one.
KNOWN_HOSTS_FLEET = Path(__file__).resolve().parents[2] / "config" / "known_hosts.fleet"
_KH = KNOWN_HOSTS_FLEET.as_posix()
SSH_PIN_OPTS = ["-o", "StrictHostKeyChecking=yes",
                "-o", "UserKnownHostsFile=" + (f'"{_KH}"' if " " in _KH else _KH)]
OUT = Path(__file__).resolve().parent / "data" / "events"

# Matches in scope: the ledger needs flag state, so a match without it is
# useless whatever its type.
SCOPE = ("(SELECT DISTINCT m.match_id FROM ktp_matches m "
         "JOIN ktp_flag_state_events f ON f.match_id=m.match_id "
         "WHERE m.match_type IN (0,2))")

QUERIES = {
    "matches": ("SELECT match_id, map_name, half, match_type, start_time, end_time "
                f"FROM ktp_matches WHERE match_id IN {SCOPE} ORDER BY start_time, half"),
    "frags": ("SELECT match_id, half, game_time, killerId, victimId, weapon "
              f"FROM hlstats_Events_Frags WHERE match_id IN {SCOPE} AND game_time IS NOT NULL "
              "ORDER BY match_id, half, game_time"),
    "flags": ("SELECT match_id, half, flag_index, flag_name, owner_team, is_initial, game_time, "
              f"event_time FROM ktp_flag_state_events WHERE match_id IN {SCOPE} "
              "ORDER BY match_id, half, game_time, id"),
    "captures": ("SELECT match_id, half, player_id, team, flag_name, event_time "
                 f"FROM ktp_flag_captures WHERE match_id IN {SCOPE} ORDER BY match_id, half, event_time"),
    "players": ("SELECT match_id, player_id, player_name, steam_id "
                f"FROM ktp_match_players WHERE match_id IN {SCOPE}"),
    "lives": ("SELECT match_id, half, player_id, boundary_kind, reason, team, round_live, game_time "
              f"FROM ktp_life_events WHERE match_id IN {SCOPE} ORDER BY match_id, half, game_time"),
    # The demo team-score labels the scoring fit prices objectives against.
    "observations": ("SELECT match_id, half, allies_score, axis_score, allies_team_id, axis_team_id, "
                     "observation_kind, source FROM ktp_team_score_observations "
                     f"WHERE observation_kind='final' AND match_id IN {SCOPE} ORDER BY match_id, half"),
}

# A client that gives up does not stop the server's query, and a long read on
# the MyISAM frag table holds up the daemon's inserts. The server stops it.
TIME_LIMIT = "SELECT /*+ MAX_EXECUTION_TIME(300000) */ "


def fetch(name, sql):
    # -N drops the header; we prepend our own so the TSV is self-describing.
    cols = sql.split("SELECT ", 1)[1].split(" FROM ", 1)[0]
    header = "\t".join(c.strip() for c in cols.split(","))
    sql = sql.replace("SELECT ", TIME_LIMIT, 1)
    out = subprocess.run(["ssh", "-o", "BatchMode=yes", *SSH_PIN_OPTS, HOST, f"mysql hlstatsx -N -e \"{sql}\""],
                         capture_output=True, encoding="utf-8", errors="replace", check=True, timeout=600).stdout
    (OUT / f"{name}.tsv").write_text(header + "\n" + out, encoding="utf-8")
    return out.count("\n")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, sql in QUERIES.items():
        print(f"{name:10s} {fetch(name, sql):>8d} rows")


if __name__ == "__main__":
    main()
