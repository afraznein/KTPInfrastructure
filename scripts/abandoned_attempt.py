"""Keep an abandoned attempt's rows out of the half that replaced it.

A half that is reset and played again on another map keeps its match id and half.
The stats daemon moves ktp_matches.start_time to the replay and leaves the first
attempt's rows where they are, so they carry the same id and half but are dated
before start_time. created_at still holds the first start, which is how such a
half is recognised.

A match without one runs its queries unchanged. For a match with one, each event
table a query names is replaced by a common table expression over the same table
that skips the abandoned time.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

# A moved start needs a map change; an ordinary one is stamped within seconds.
MOVED_START_SECONDS = 30
# start_time comes from the game server's clock, created_at from the daemon's.
CLOCK_SLACK_SECONDS = 10

# The event clock of every table that can hold both attempts' rows, all in the
# server's local time. ktp_ac_weapon_fires is UTC and is handled apart.
EVENT_CLOCKS = {
    "hlstats_Events_Frags": "eventTime",
    "hlstats_Events_Teamkills": "eventTime",
    "hlstats_Events_Suicides": "eventTime",
    "hlstats_Events_Statsme": "eventTime",
    "hlstats_Events_Statsme2": "eventTime",
    "hlstats_Events_PlayerActions": "eventTime",
    "hlstats_Events_PlayerPlayerActions": "eventTime",
    "ktp_assist_events": "event_time",
    "ktp_damage_events": "event_time",
    "ktp_duel_stats": "event_time",
    "ktp_flag_captures": "event_time",
    "ktp_flag_state_events": "event_time",
    "ktp_grenade_entity_events": "event_time",
    "ktp_grenade_throw_events": "event_time",
    "ktp_life_events": "event_time",
    "ktp_objective_attempt_events": "event_time",
    "ktp_position_samples": "event_time",
    "ktp_score_events": "event_time",
    "ktp_shot_events": "event_time",
    "ktp_net_clients": "ts",
    "ktp_net_intervals": "ts",
    "ktp_net_sessions": "ts",
}

# The columns the report reads. created_at is the first attempt's receipt, since
# the daemon updates the row in place, so a replaced manifest is dated by itself.
_MANIFEST_COLUMNS = (
    "id", "server_id", "match_id", "half", "map_name", "producer",
    "producer_version", "schema_version", "capabilities", "position_interval",
    "map_revision_algorithm", "map_revision_sha256", "event_epoch", "event_time",
)


def halves_sql(match_literal: str) -> str:
    return ("SELECT half, UNIX_TIMESTAMP(start_time) AS start_epoch, "
            "UNIX_TIMESTAMP(created_at) AS created_epoch "
            f"FROM ktp_matches WHERE match_id = {match_literal}")


def abandoned_windows(halves: Iterable[dict[str, Any]]) -> list[tuple[int, int]]:
    """[from, until) epochs in which every row of the match belongs to a dropped attempt.

    A window stops at the first current start after it, so when two halves were
    replayed the later half's window does not swallow the earlier half's replay.
    """
    rows = [(int(row["start_epoch"]), int(row["created_epoch"])) for row in halves
            if row.get("start_epoch") is not None and row.get("created_epoch") is not None]
    windows = []
    for start, created in rows:
        if start - created <= MOVED_START_SECONDS:
            continue
        begin = created - CLOCK_SLACK_SECONDS
        windows.append((begin, min(other for other, _ in rows if other > begin)))
    return sorted(windows)


def without_abandoned(sql: str, match_literal: str, windows: list[tuple[int, int]],
                      database: str) -> str:
    """`sql` reading every event table without the rows dated inside `windows`."""
    if not windows:
        return sql

    def inside(clock: str) -> str:
        return "(" + " OR ".join(
            f"({clock} >= FROM_UNIXTIME({begin}) AND {clock} < FROM_UNIXTIME({until}))"
            for begin, until in windows) + ")"

    def named(table: str) -> bool:
        return re.search(rf"\b(?:FROM|JOIN)\s+{table}\b", sql, re.IGNORECASE) is not None

    # The qualified name is the stored table; the bare one is the expression.
    # IS NOT TRUE keeps a row whose clock or match id is NULL.
    views = []
    for table, clock in EVENT_CLOCKS.items():
        if not named(table):
            continue
        ours = f"match_id = {match_literal}"
        if table == "hlstats_Events_Frags":
            ours = f"({ours} OR (match_id IS NULL AND producer_match_id = {match_literal}))"
        views.append(f"{table} AS (SELECT * FROM {database}.{table} "
                     f"WHERE ({ours} AND {inside(clock)}) IS NOT TRUE)")
    if named("ktp_ac_weapon_fires"):
        utc = "TIMESTAMPDIFF(SECOND, '1970-01-01 00:00:00', fired_at_utc)"
        bounds = " OR ".join(f"({utc} >= {begin} AND {utc} < {until})"
                             for begin, until in windows)
        views.append("ktp_ac_weapon_fires AS (SELECT * FROM "
                     f"{database}.ktp_ac_weapon_fires WHERE (match_id = {match_literal} "
                     f"AND ({bounds})) IS NOT TRUE)")
    if named("ktp_match_players"):
        # joined_at stays at the first attempt, so a player who came back is known
        # by a kill or death outside it; one who did not never played the match.
        views.append(
            f"ktp_match_players AS (SELECT p.* FROM {database}.ktp_match_players p "
            f"WHERE (p.match_id = {match_literal} AND {inside('p.joined_at')} "
            f"AND NOT EXISTS (SELECT 1 FROM {database}.hlstats_Events_Frags f "
            f"WHERE f.match_id = {match_literal} "
            "AND (f.killerId = p.player_id OR f.victimId = p.player_id) "
            f"AND {inside('f.eventTime')} IS NOT TRUE)) IS NOT TRUE)")
    if named("ktp_capture_manifests"):
        views.append(
            f"ktp_capture_manifests AS (SELECT {', '.join(_MANIFEST_COLUMNS)}, "
            f"CASE WHEN match_id = {match_literal} AND {inside('created_at')} "
            "THEN event_time ELSE created_at END AS created_at "
            f"FROM {database}.ktp_capture_manifests)")
    if not views:
        return sql

    # An index hint names the stored table's index, which an expression has not got.
    body = re.sub(r"\bFORCE\s+INDEX\s*\([^)]*\)", "", sql, flags=re.IGNORECASE)
    lead = re.match(r"(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*", body, re.DOTALL).end()
    head, rest = body[:lead], body[lead:]
    prefix = "WITH " + ",\n".join(views)
    opening = re.match(r"(WITH|SELECT)\b(\s+RECURSIVE\b)?", rest, re.IGNORECASE)
    if opening is None or opening.group(2):
        raise ValueError("cannot leave an abandoned attempt out of this statement")
    if opening.group(1).upper() == "WITH":
        return f"{head}{prefix},\n{rest[opening.end():]}"
    return f"{head}{prefix}\n{rest}"


class WithoutAbandoned:
    """A database handle whose reads skip one match's abandoned attempts."""

    def __init__(self, db: Any, match_literal: str,
                 windows: list[tuple[int, int]], database: str) -> None:
        self._db = db
        self._match_literal = match_literal
        self.windows = windows
        self._database = database

    def sql(self, query: str) -> str:
        return self._db.sql(without_abandoned(
            query, self._match_literal, self.windows, self._database))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._db, name)
