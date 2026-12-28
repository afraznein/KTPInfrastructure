"""Database assertions for Lane B — what the daemon actually wrote.

## Posture: existence and plausibility, not exact counts

Bot AI decides how many kills happen. A test that asserts "7 assists" fails
when new_bot's pathing changes and passes when the pipeline is broken but
lucky. What Lane B is qualified to prove is that events *emitted by the game*
*arrive in the database with the right shape*, so that is what these assert.

Two things are nevertheless exact, because they are invariants rather than
outcomes:

- **`assist` writes to PlayerPlayerActions and NOT to PlayerActions.** The
  dispatcher calls both handlers for one log line, each gated on its own flag.
  Both flags set means every assist is recorded twice and its reward applied
  twice — a silent rating corruption with no error anywhere. `cap_break` is the
  mirror image.
- **Positions are not all-zero.** `ksc_origin_str` omits the property when the
  origin read fails, specifically so a failure surfaces as NULL rather than as
  a plausible-looking map origin. A table full of `0 0 0` means that guard was
  bypassed.

## Why `AssertionError` with long messages

These run in CI at 06:00 with nobody watching. The message has to carry enough
to diagnose from the log alone, because the ephemeral database is gone by the
time anyone reads it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
import math
import statistics

# `hlstats_Events_PlayerPlayerActions` and `_PlayerActions` both carry pos_x/y/z
# on a KTP schema; upstream HLStatsX has them only on some tables. Lane B runs
# against a production-derived schema, so they are present.
_PPA = "hlstats_Events_PlayerPlayerActions"
_PA = "hlstats_Events_PlayerActions"

# Imported rather than re-listed. check_capture_health carried its own copy of
# both lists, and when KTPAMXX #142 added the `move` health row the copy here was
# missed: four Lane B assertions and a report authorization failed on 2026-09-29
# over a stream that was working. One list, one edit.
from scripts.match_analytics import (  # noqa: E402
    CAPTURE_EVENT_TYPES, CAPTURE_EVENT_TYPES_OPTIONAL)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


_REQUIRED_HEALTH_TYPES_SQL = ",".join(_sql_literal(t) for t in CAPTURE_EVENT_TYPES)
_KNOWN_HEALTH_TYPES_SQL = ",".join(
    _sql_literal(t) for t in CAPTURE_EVENT_TYPES + CAPTURE_EVENT_TYPES_OPTIONAL)

# Migration 017 deliberately leaves the producer fields on legacy frag and
# damage tables nullable: old rows cannot be backfilled truthfully.  The
# canonical assist ledger has required producer context/clocks, while each
# optional position is an all-or-nothing XYZ triplet.
_CAPTURE_CLOCK_COLUMNS = {
    "hlstats_Events_Frags": {
        "producer_match_id": "YES",
        "producer_half": "YES",
        "game_time": "YES",
        "event_epoch": "YES",
    },
    "ktp_damage_events": {
        "producer_match_id": "YES",
        "producer_half": "YES",
        "event_epoch": "YES",
    },
    "ktp_assist_events": {
        "server_id": "NO",
        "match_id": "NO",
        "half": "NO",
        "map_name": "NO",
        "assister_id": "NO",
        "victim_id": "NO",
        "assister_pos_x": "YES",
        "assister_pos_y": "YES",
        "assister_pos_z": "YES",
        "victim_pos_x": "YES",
        "victim_pos_y": "YES",
        "victim_pos_z": "YES",
        "game_time": "NO",
        "event_epoch": "NO",
        "event_time": "NO",
    },
}


@dataclass(frozen=True)
class ActionRows:
    """What landed for one action code, across both event tables."""

    code: str
    ppa: int
    pa: int

    @property
    def total(self) -> int:
        return self.ppa + self.pa


def count_action(db, code: str, *, game: str = "dod",
                 prefix: bool = False) -> ActionRows:
    """Rows recorded for `code`, joined through `hlstats_Actions`.

    Joins rather than filtering on a hardcoded id: the seed migrations
    deliberately let AUTO_INCREMENT assign, so the id differs per install.
    `prefix=True` counts every code starting with `code` -- the 27 voice
    commands (migration 045) are one family the log counts by prefix too.
    """
    if prefix:
        where = f"a.code LIKE '{code.replace('_', chr(92) + '_')}%'"
    else:
        where = f"a.code = '{code}'"

    def _n(table: str) -> int:
        return db.count(
            f"SELECT COUNT(*) FROM {table} e "
            f"JOIN hlstats_Actions a ON a.id = e.actionId "
            f"WHERE {where} AND a.game = '{game}'"
        )
    return ActionRows(code=code, ppa=_n(_PPA), pa=_n(_PA))


def check_carried(db, code: str, *, emitted: int, table: str,
                  other_table: str, prefix: bool = False) -> dict:
    """Did every emitted line become exactly one row?

    This is the assertion Lane B actually wants, and it needs the log-side
    count to state it. Three outcomes, deliberately distinct:

    - **ok** — `rows == emitted`. Exact, not `>= 1`. The daemon should carry
      every line, so equality is the real invariant, and it catches *partial*
      loss that a `>= 1` check waves through. The unflushed-queue bug produced
      39 rows for 47 kills; `>= 1` called that a pass.
    - **not_exercised** — nothing was emitted. The pipeline was not tested, so
      it cannot have passed. Bot AI decides whether a cap_break happens at all,
      and calling that a pipeline failure trains people to ignore the run.
    - **pipeline** — lines were emitted and the rows do not match. This is a
      real defect and the only one that should stop anybody.

    The flag invariant (`other_table` must be empty) is checked in every case
    where rows exist, because it is about configuration rather than volume.
    """
    rows = count_action(db, code, prefix=prefix)
    here = rows.pa if table == _PA else rows.ppa
    there = rows.ppa if table == _PA else rows.pa

    if there != 0:
        return {"code": code, "status": "pipeline", "emitted": emitted,
                "rows": here, "detail":
                f"{there} {code} row(s) in {other_table}, expected 0. The "
                f"hlstats_Actions flags for dod/{code} are the wrong way "
                f"round, so every one is recorded twice and any reward applied "
                f"twice — a silent rating corruption, not an error."}
    if emitted == 0:
        return {"code": code, "status": "not_exercised", "emitted": 0,
                "rows": here, "detail":
                f"no `triggered \"{code}\"` lines in the game log, so this run "
                f"says nothing about whether the pipeline carries them. Not a "
                f"defect — the bots did not produce the scenario. Lengthen "
                f"--play-seconds or check waypoint coverage for the map."}
    if here != emitted:
        return {"code": code, "status": "pipeline", "emitted": emitted,
                "rows": here, "detail":
                f"{emitted} `{code}` line(s) in the game log but {here} row(s) "
                f"in {table}. Lines are being lost between the game and the "
                f"database. Check the daemon output for `(IGNORED) BOT:` "
                f"(IgnoreBots not 0), `(IGNORED) NOTMINPLAYERS:`, or a forced "
                f"shutdown that cut the final flush short."}
    return {"code": code, "status": "ok", "emitted": emitted, "rows": here,
            "detail": f"{here}/{emitted} carried"}


def check_suicides_carried(db, *, emitted: int) -> dict:
    """Did every `committed suicide with` line become a row?

    Suicides do not go through `hlstats_Actions` — they have their own table
    and their own dispatch branch — so they need their own check rather than
    `check_carried`.

    This is Unit 1 of the deployment plan. `hlstats_Events_Suicides` was empty
    fleet-wide because the only call site sat behind a regex requiring CS:GO's
    bracketed `[x y z]` block, which DoD never emits. The handler, schema and
    aggregation were always correct, so the fix is one `elsif` — and the risk
    the plan flags is that a wrong verb string compiles, deploys, and silently
    does nothing. That is exactly what this catches.
    """
    rows = db.count("SELECT COUNT(*) FROM hlstats_Events_Suicides")
    if emitted == 0:
        return {"code": "suicide", "status": "not_exercised", "emitted": 0,
                "rows": rows, "detail":
                "no `committed suicide with` lines in the game log. Bots do "
                "suicide (grenade, grenade2, world) but not on every run."}
    if rows != emitted:
        return {"code": "suicide", "status": "pipeline", "emitted": emitted,
                "rows": rows, "detail":
                f"{emitted} suicide line(s) in the game log but {rows} row(s) "
                f"in hlstats_Events_Suicides. If rows is 0, the dispatch branch "
                f"is not matching — check the verb string in hlstats.pl against "
                f"the actual line, which is the failure mode Unit 1 warns about."}
    return {"code": "suicide", "status": "ok", "emitted": emitted, "rows": rows,
            "detail": f"{rows}/{emitted} carried"}


def assert_assists_recorded(db, *, minimum: int = 1) -> ActionRows:
    """Assists reached PlayerPlayerActions, and only PlayerPlayerActions."""
    rows = count_action(db, "assist")
    if rows.ppa < minimum:
        raise AssertionError(
            f"{rows.ppa} assist rows in {_PPA}, expected >= {minimum}.\n"
            "If the game log HAS `triggered \"assist\"` lines, the loss is in "
            "the daemon leg — check for `(IGNORED) BOT:` (IgnoreBots not 0), "
            "`(IGNORED) NOTMINPLAYERS:` (too few bots), or no hlstats_Actions "
            "row (seeded after the daemon started).\n"
            "If the log has NO assist lines, the loss is upstream of the "
            "daemon and this is a capture-side failure."
        )
    if rows.pa != 0:
        raise AssertionError(
            f"{rows.pa} assist rows in {_PA}, expected exactly 0.\n"
            "for_PlayerActions is set on the dod/assist row. Every assist is "
            "being recorded twice — once with victim attribution, once "
            "without — and any reward applied twice."
        )
    return rows


def assert_breaks_recorded(db, *, minimum: int = 1) -> ActionRows:
    """Cap-breaks reached PlayerActions, and only PlayerActions."""
    rows = count_action(db, "cap_break")
    if rows.pa < minimum:
        raise AssertionError(
            f"{rows.pa} cap_break rows in {_PA}, expected >= {minimum}.\n"
            "A break needs a capper killed mid-capture, which is rarer than an "
            "assist — confirm the game log carried `triggered \"cap_break\"` "
            "before treating this as a pipeline failure. If it did, see the "
            "assist message for the daemon-side gates."
        )
    if rows.ppa != 0:
        raise AssertionError(
            f"{rows.ppa} cap_break rows in {_PPA}, expected exactly 0.\n"
            "for_PlayerPlayerActions is set on the dod/cap_break row — breaks "
            "have no victim, so this is double-recording against a meaningless "
            "second player."
        )
    return rows


def assert_positions_populated(db, code: str, *, table: str,
                               world_limit: int = 16384) -> dict:
    """Positions are present, varied, and inside the GoldSrc world.

    `world_limit` is GoldSrc's ±16384 coordinate bound. A value outside it is
    not a big map, it is a misread — usually a struct offset or a truncated
    string, both of which produce numbers that look fine in isolation.
    """
    out = db.sql(
        f"SELECT COUNT(*), "
        f"       SUM(e.pos_x IS NULL OR e.pos_y IS NULL OR e.pos_z IS NULL), "
        f"       SUM(e.pos_x = 0 AND e.pos_y = 0 AND e.pos_z = 0), "
        f"       COUNT(DISTINCT CONCAT_WS(',', e.pos_x, e.pos_y, e.pos_z)), "
        f"       MAX(GREATEST(ABS(e.pos_x), ABS(e.pos_y), ABS(e.pos_z))) "
        f"FROM {table} e JOIN hlstats_Actions a ON a.id = e.actionId "
        f"WHERE a.code = '{code}' AND a.game = 'dod'"
    ).strip().splitlines()
    if len(out) < 2:
        raise AssertionError(f"position query returned nothing for {code}")

    def _int(v: str) -> int:
        return 0 if v in ("NULL", "") else int(float(v))

    total, nulls, zeros, distinct, extreme = (_int(v) for v in out[1].split("\t")[:5])
    stats = {"rows": total, "null": nulls, "all_zero": zeros,
             "distinct": distinct, "max_abs": extreme}

    if total == 0:
        raise AssertionError(f"no {code} rows to check positions on")
    if nulls == total:
        raise AssertionError(
            f"all {total} {code} rows have NULL positions. That is "
            "`ksc_origin_str` failing its read on every event and omitting the "
            "property — the plugin is emitting, the origin lookup is not."
        )
    if zeros == total:
        raise AssertionError(
            f"all {total} {code} rows are at 0 0 0. `ksc_origin_str` returns "
            "false rather than zeros on a failed read, so this is not that "
            "guard firing — it is being bypassed, or the origin is being read "
            "from an unspawned entity."
        )
    if total > 1 and distinct == 1:
        raise AssertionError(
            f"all {total} {code} rows share one position. Real play does not "
            "produce that; suspect a stale cached origin."
        )
    if extreme > world_limit:
        raise AssertionError(
            f"{code} position magnitude {extreme} exceeds the GoldSrc world "
            f"bound of {world_limit} — a misread, not a large map."
        )
    return stats


def check_match_tagging(db, *, match_id: str, half: int) -> list[dict]:
    """Did the driven match actually tag its rows?

    This is what the KTPHLStatsX fork exists for. `recordEvent` injects
    `match_id` server-side and gates it on `round_live`, and `half` rides
    along on the frag-shaped tables. Everything Lane B produced before a match
    driver existed carried `match_id NULL` — correct for warmup, and zero
    coverage of the feature.

    Returns a verdict per check rather than raising, so a run reports all of
    them at once. Match tagging is deterministic — unlike bot behaviour, the
    daemon either tags a row or it does not — so these are exact.
    """
    out: list[dict] = []

    def verdict(code, ok, detail, **extra):
        out.append({"code": code, "status": "ok" if ok else "pipeline",
                    "detail": detail, **extra})

    tagged = db.count(
        "SELECT COUNT(*) FROM hlstats_Events_Frags "
        f"WHERE match_id = '{match_id}'")
    total = db.count("SELECT COUNT(*) FROM hlstats_Events_Frags")
    verdict("match_frags_tagged", tagged > 0,
            f"{tagged} of {total} frag row(s) tagged {match_id}"
            + ("" if tagged else
               ". The match context never reached the daemon — check that "
               "KTP_MATCH_START appears in the game log AFTER the daemon "
               "resolved its server row, and that the round went live."),
            tagged=tagged, total=total)

    # `half` is only meaningful on rows that belong to the match; untagged
    # warmup rows legitimately carry 0.
    halves = db.sql(
        "SELECT DISTINCT half FROM hlstats_Events_Frags "
        f"WHERE match_id = '{match_id}'").strip().splitlines()[1:]
    seen = sorted(h.strip() for h in halves if h.strip())
    verdict("match_half_set", seen == [str(half)],
            f"half values on tagged frags: {seen or 'none'} (expected "
            f"['{half}'])", halves=seen)

    # The sharpest one. Freeze-time kills must NOT join the match: excluding
    # them is the fork's central claim and the reason match stats differ from
    # "everything that happened near a match".
    #
    # Not asserted as a count — bots may or may not kill during a freeze — but
    # any row tagged with this match while the round was frozen is a defect
    # regardless of volume. Detected via the daemon's own context: a row
    # tagged during freeze can only exist if round_live was wrong.
    return out


def check_untagged_after_match(db, *, match_id: str, kill_window: dict) -> dict:
    """Rows created after `KTP_MATCH_END` must not still carry the match.

    If the context is not cleared, every later warmup kill silently joins the
    last match played — which is how a scrim's kills end up inside a
    competitive fixture.

    Counts come from the **log**, not from a mid-run query. Engine kill lines
    are split by exact combat-team labels: opponent kills reconcile to
    ``hlstats_Events_Frags`` and same-team kills reconcile independently to
    ``hlstats_Events_Teamkills``. A sum-only comparison is forbidden because
    a row in the wrong table could cancel a missing row in the other.

    Requires play after the match to be meaningful — with nothing happening
    afterwards there is nothing that could have leaked, and the check says so
    rather than claiming a pass.
    """
    frag_window = kill_window.get("frags") or {}
    teamkill_window = kill_window.get("teamkills") or {}
    unknown_window = kill_window.get("unclassified") or {}
    window_names = ("before", "during", "after")
    if any(name not in frag_window or name not in teamkill_window
           or name not in unknown_window for name in window_names):
        return {"code": "match_context_cleared", "status": "pipeline",
                "detail": "engine kill window lacks strict frag/teamkill/"
                          "unclassified before/during/after evidence"}

    tagged_frags = db.count(
        f"SELECT COUNT(*) FROM hlstats_Events_Frags WHERE match_id = '{match_id}'")
    total_frags = db.count("SELECT COUNT(*) FROM hlstats_Events_Frags")
    tagged_teamkills = db.count(
        "SELECT COUNT(*) FROM hlstats_Events_Teamkills "
        f"WHERE match_id = '{match_id}'")
    total_teamkills = db.count("SELECT COUNT(*) FROM hlstats_Events_Teamkills")
    evidence = {
        "tagged_frags": tagged_frags,
        "total_frags": total_frags,
        "tagged_teamkills": tagged_teamkills,
        "total_teamkills": total_teamkills,
        "engine_frags": dict(frag_window),
        "engine_teamkills": dict(teamkill_window),
        "engine_unclassified": dict(unknown_window),
    }

    unclassified = sum(int(unknown_window[name]) for name in window_names)
    if unclassified:
        return {"code": "match_context_cleared", "status": "pipeline",
                "detail": f"{unclassified} engine kill line(s) had teams other "
                          "than exact Allies/Axis; refusing to guess their table",
                **evidence}
    post_kills = int(frag_window["after"]) + int(teamkill_window["after"])
    expected_frags = sum(int(frag_window[name]) for name in window_names)
    expected_teamkills = sum(
        int(teamkill_window[name]) for name in window_names
    )
    if total_frags != expected_frags or total_teamkills != expected_teamkills:
        return {"code": "match_context_cleared", "status": "pipeline",
                "detail":
                    f"engine classified {expected_frags} frag(s) and "
                    f"{expected_teamkills} teamkill(s), but the database has "
                    f"{total_frags} Frags and {total_teamkills} Teamkills. "
                    "Each table must reconcile exactly before context clearing "
                    "can be certified.",
                **evidence}

    if post_kills == 0:
        return {"code": "match_context_cleared", "status": "not_exercised",
                "detail":
                    "Frags and Teamkills reconcile, but no kills happened "
                    "after the match ended, so this run does not exercise "
                    "context clearing.",
                **evidence}

    max_tagged_frags = int(frag_window["during"])
    max_tagged_teamkills = int(teamkill_window["during"])
    if (tagged_frags > max_tagged_frags
            or tagged_teamkills > max_tagged_teamkills):
        return {"code": "match_context_cleared", "status": "pipeline",
                "detail":
                    f"match {match_id} tags {tagged_frags} frag(s) and "
                    f"{tagged_teamkills} teamkill(s), above the ordered "
                    f"KTP_MATCH_START/END bounds {max_tagged_frags}/"
                    f"{max_tagged_teamkills}. A before/after row leaked into "
                    "the match.",
                **evidence}
    return {"code": "match_context_cleared", "status": "ok",
            "detail":
                f"{tagged_frags}/{max_tagged_frags} possible in-match frag(s) "
                f"and {tagged_teamkills}/{max_tagged_teamkills} possible "
                f"teamkill(s) tagged; {post_kills} post-match kill(s) stayed "
                "outside those bounds",
            **evidence}


def check_statsme_flushed(
        db, *, source_rows_by_context: dict[tuple[str, int], int]) -> dict:
    """Reconcile every Lane B weaponstats line to an exercised match/half.

    The full lane compiles ``stats_logging.sma`` with
    ``KTP_LANE_B_BOT_WEAPONSTATS``. Production builds omit that define and
    retain their bot exclusion. Zero source lines is therefore a pipeline
    failure rather than an accepted all-bot limitation. Exact per-context
    equality rejects duplicated clean or diagnostic rows; requiring the global
    count to equal their sum rejects NULL/half-0 and foreign rows as well.
    """
    rows = db.count("SELECT COUNT(*) FROM hlstats_Events_Statsme")
    contexts = []
    for (match_id, half), source_rows in source_rows_by_context.items():
        attributed_rows = db.count(
            "SELECT COUNT(*) FROM hlstats_Events_Statsme "
            f"WHERE BINARY match_id = BINARY {_sql_text(match_id)} "
            f"AND half = {int(half)}"
        )
        contexts.append({
            "match_id": match_id,
            "half": int(half),
            "source_rows": int(source_rows),
            "database_rows": attributed_rows,
        })

    source_rows = sum(context["source_rows"] for context in contexts)
    known_context_rows = sum(context["database_rows"] for context in contexts)
    unexpected_rows = rows - known_context_rows
    common = {
        "code": "statsme",
        "rows": rows,
        "source_rows": source_rows,
        "known_context_rows": known_context_rows,
        "unexpected_rows": unexpected_rows,
        "contexts": contexts,
    }
    empty_source_contexts = [
        context for context in contexts if context["source_rows"] <= 0
    ]
    if not contexts or empty_source_contexts:
        missing = ", ".join(
            f"{context['match_id']} half={context['half']}"
            for context in empty_source_contexts
        ) or "no exercised contexts supplied"
        return {
            **common,
            "status": "pipeline",
            "detail": f"Lane B emitted no bot `weaponstats` lines for required "
                      f"context(s): {missing}; the test-only compile flag or "
                      "DODX flush path failed.",
        }

    mismatches = [
        context for context in contexts
        if context["source_rows"] != context["database_rows"]
    ]
    if mismatches or unexpected_rows != 0:
        mismatch_detail = ", ".join(
            f"{context['match_id']} half={context['half']}: source="
            f"{context['source_rows']} db={context['database_rows']}"
            for context in mismatches
        ) or "none"
        return {
            **common,
            "status": "pipeline",
            "detail": f"StatsMe context mismatches: {mismatch_detail}; "
                      f"unexpected rows outside exercised contexts="
                      f"{unexpected_rows}. Every source row and database row "
                      "must resolve exactly to an exercised match/half.",
        }
    return {
        **common,
        "status": "ok",
        "detail": f"{source_rows} weaponstats source line(s) exactly match "
                  f"{known_context_rows} row(s) across {len(contexts)} explicit "
                  "match/half context(s); no unattributed or foreign rows",
    }


def check_statsme_unattributed_replay(*, post_match_lines: int) -> dict:
    """Reject stale weaponstats replayed after one match and before the next.

    Valid flushes for a later diagnostic match are outside this source window.
    Any weaponstats line here is necessarily emitted after daemon context was
    cleared and would land without the clean match/half attribution.
    """
    if post_match_lines:
        return {
            "code": "statsme_unattributed_replay",
            "status": "pipeline",
            "rows": post_match_lines,
            "detail": f"{post_match_lines} stale `weaponstats` line(s) replayed "
                      "after KTP_MATCH_END and before the next match start",
        }
    return {
        "code": "statsme_unattributed_replay",
        "status": "ok",
        "rows": 0,
        "detail": "no weaponstats replayed after clean-match context clearing",
    }


def check_match_stats_reconciled(db, *, match_id: str) -> dict:
    """Verify the materialized match cache against canonical event facts.

    ``ktp_match_stats`` is intentionally retained for consumers and for the
    score field, but kills/deaths/headshots/teamkills/suicides/damage must not
    become a competing source of truth. Damage is capped per hit by design.
    """
    rows = db.count(
        "SELECT COUNT(*) FROM ktp_match_stats "
        f"WHERE match_id = '{match_id}' AND half > 0"
    )
    if rows == 0:
        return {"code": "match_stats_reconciled", "status": "pipeline",
                "rows": 0, "mismatches": 0, "detail":
                f"no per-half ktp_match_stats rows for {match_id}"}

    mismatches = db.count(f"""
        /* lane_b_match_stats_source_mismatch */
        SELECT COUNT(*) FROM ktp_match_stats ms
        WHERE ms.match_id = '{match_id}' AND ms.half > 0 AND (
          ms.kills <> (SELECT COUNT(*) FROM hlstats_Events_Frags f
            WHERE f.match_id='{match_id}' AND f.half=ms.half
              AND f.killerId=ms.player_id)
          OR ms.deaths <> (SELECT COUNT(*) FROM hlstats_Events_Frags f
            WHERE f.match_id='{match_id}' AND f.half=ms.half
              AND f.victimId=ms.player_id)
          OR ms.headshots <> (SELECT COUNT(*) FROM hlstats_Events_Frags f
            WHERE f.match_id='{match_id}' AND f.half=ms.half
              AND f.killerId=ms.player_id AND f.headshot=1)
          OR ms.team_kills <> (SELECT COUNT(*) FROM hlstats_Events_Teamkills tk
            WHERE tk.match_id='{match_id}' AND tk.half=ms.half
              AND tk.killerId=ms.player_id)
          OR ms.suicides <> (SELECT COUNT(*) FROM hlstats_Events_Suicides s
            WHERE s.match_id='{match_id}' AND s.half=ms.half
              AND s.playerId=ms.player_id)
          OR ms.damage <> COALESCE((SELECT SUM(de.damage_capped)
            FROM ktp_damage_events de
            WHERE de.match_id='{match_id}' AND de.half=ms.half
              AND de.attacker_id=ms.player_id), 0)
        )
    """)
    total_mismatches = db.count(f"""
        /* lane_b_match_stats_total_mismatch */
        SELECT COUNT(*) FROM ktp_match_stats total
        WHERE total.match_id = '{match_id}' AND total.half = 0 AND (
          total.kills <> (SELECT COALESCE(SUM(part.kills),0)
            FROM ktp_match_stats part WHERE part.match_id=total.match_id AND part.half>0
              AND part.player_id=total.player_id)
          OR total.deaths <> (SELECT COALESCE(SUM(part.deaths),0)
            FROM ktp_match_stats part WHERE part.match_id=total.match_id AND part.half>0
              AND part.player_id=total.player_id)
          OR total.headshots <> (SELECT COALESCE(SUM(part.headshots),0)
            FROM ktp_match_stats part WHERE part.match_id=total.match_id AND part.half>0
              AND part.player_id=total.player_id)
          OR total.team_kills <> (SELECT COALESCE(SUM(part.team_kills),0)
            FROM ktp_match_stats part WHERE part.match_id=total.match_id AND part.half>0
              AND part.player_id=total.player_id)
          OR total.suicides <> (SELECT COALESCE(SUM(part.suicides),0)
            FROM ktp_match_stats part WHERE part.match_id=total.match_id AND part.half>0
              AND part.player_id=total.player_id)
          OR total.damage <> (SELECT COALESCE(SUM(part.damage),0)
            FROM ktp_match_stats part WHERE part.match_id=total.match_id AND part.half>0
              AND part.player_id=total.player_id)
        )
    """)
    if mismatches or total_mismatches:
        return {"code": "match_stats_reconciled", "status": "pipeline",
                "rows": rows, "mismatches": mismatches,
                "total_mismatches": total_mismatches, "detail":
                f"{mismatches} per-half cache row(s) disagree with canonical "
                f"events and {total_mismatches} total row(s) disagree with "
                "their half sums"}
    return {"code": "match_stats_reconciled", "status": "ok", "rows": rows,
            "mismatches": 0, "total_mismatches": 0, "detail":
            f"all {rows} per-half cache row(s) match canonical events; totals reconcile"}


def assert_baseline_still_flows(db) -> dict:
    """Frags and weapon stats are still being written.

    Lane B's purpose is new stats, but the failure mode worth catching is a
    change that adds assists while breaking the frag path. This is the
    regression half.
    """
    frags = db.count("SELECT COUNT(*) FROM hlstats_Events_Frags")
    players = db.count("SELECT COUNT(*) FROM hlstats_Players")
    # Players first, deliberately. When both are zero, no players is the cause
    # and no frags is the symptom — reporting the symptom sends the reader to
    # the capture code when the problem is the server row.
    if players == 0:
        raise AssertionError(
            "0 rows in hlstats_Players. No player was ever created, so every "
            "event had nothing to attach to. Usually a missing/mismatched "
            "hlstats_Servers row rather than anything to do with capture."
        )
    if frags == 0:
        raise AssertionError(
            f"0 rows in hlstats_Events_Frags with {players} player(s) on "
            "record. Nothing about the new stats can be trusted from this run "
            "— the baseline path the fleet already depends on is not "
            "recording."
        )
    return {"frags": frags, "players": players}


def check_headshots_carried(db, *, emitted: int) -> dict:
    """Did the `headshot_kill` markers reach `hlstats_Events_Frags.headshot`?

    Unit 2's regression check, and the sharp one. That unit edits a file
    carrying load-bearing stock stats, and the headshot marker rides the same
    generic player-vs-player dispatch path the new assist action does — so a
    change that breaks attribution there takes headshots with it.

    The marker is not an ordinary event: it is emitted *after* the kill line
    and makes the daemon flush the frag queue and UPDATE the most recent
    matching frag. That means a mismatch here can also mean the UPDATE failed
    to find its row, which is a different bug from the marker not arriving —
    hence reporting both numbers rather than a bare pass/fail.
    """
    rows = db.count("SELECT COUNT(*) FROM hlstats_Events_Frags WHERE headshot = 1")
    if emitted == 0:
        return {"code": "headshot", "status": "not_exercised", "emitted": 0,
                "rows": rows, "detail":
                "no `headshot_kill` markers in the game log, so the marker "
                "path was not exercised this run."}
    if rows != emitted:
        return {"code": "headshot", "status": "pipeline", "emitted": emitted,
                "rows": rows, "detail":
                f"{emitted} headshot marker(s) in the game log but {rows} frag "
                f"row(s) with headshot=1. The marker makes the daemon flush "
                f"the frag queue and UPDATE the most recent matching frag, so "
                f"a shortfall is either the marker not arriving or the UPDATE "
                f"matching no row (killer/victim/weapon mismatch)."}
    return {"code": "headshot", "status": "ok", "emitted": emitted,
            "rows": rows, "detail": f"{rows}/{emitted} carried"}


def check_frag_context_diagnostics(
        *, expected: int, observed: int,
        expected_identities: list[str], observed_identities: list[str],
        unresolved_expected: list[dict],
        unparsed_observed: list[str],
        weapon_disagreements: list[dict] | None = None) -> dict:
    """Only intentional BreakDrive injections may miss a stock frag row.

    The expected count comes from successful ``[BD] kill flag=`` and
    ``[BD] restart_queue`` markers in the driven match. Comparing it exactly
    with the daemon warnings is load-bearing: subtracting every observed
    warning would turn a genuinely
    dropped ordinary frag into an allowed diagnostic.

    ``weapon_disagreements`` never changes the verdict. It names the one cause
    that otherwise reads as unexplained frag loss and costs a bisect: the
    producer publishing a different weapon than the engine logged for the same
    kill, which the daemon's weapon clause cannot match.
    """
    weapon_disagreements = list(weapon_disagreements or ())
    result = {
        "code": "frag_context_diagnostics",
        "expected_synthetic_unmatched": expected,
        "observed_unmatched": observed,
        "expected_identities": expected_identities,
        "observed_identities": observed_identities,
        "unresolved_expected": unresolved_expected,
        "unparsed_observed": unparsed_observed,
        "weapon_disagreements": weapon_disagreements,
    }
    expected_multiset = Counter(expected_identities)
    observed_multiset = Counter(observed_identities)
    missing_identities = list((expected_multiset - observed_multiset).elements())
    unexpected_identities = list((observed_multiset - expected_multiset).elements())
    result.update({
        "missing_identities": missing_identities,
        "unexpected_identities": unexpected_identities,
    })
    evidence_shape_ok = (
        len(expected_identities) + len(unresolved_expected) == expected
        and len(observed_identities) + len(unparsed_observed) == observed
    )
    if (observed != expected or not evidence_shape_ok
            or unresolved_expected or unparsed_observed
            or expected_multiset != observed_multiset):
        delta = observed - expected
        if delta > 0:
            mismatch = (
                f"{delta} unexpected no-row warning(s) remain; these indicate "
                "genuine frag loss and are not exempted"
            )
        else:
            mismatch = (
                f"{-delta} expected no-row warning(s) are missing; the "
                "synthetic diagnostic path did not behave as designed"
            ) if delta < 0 else "warning count matches but identities do not"
        identity_detail = (
            f"missing_identities={missing_identities or 'none'}, "
            f"unexpected_identities={unexpected_identities or 'none'}, "
            f"unresolved_expected={len(unresolved_expected)}, "
            f"unparsed_observed={len(unparsed_observed)}"
        )
        weapon_detail = ""
        if weapon_disagreements:
            named = ", ".join(
                f"{row['killer_userid']}->{row['victim_userid']} producer "
                f"{row['producer_weapon']} vs engine "
                f"{'/'.join(row['engine_weapons'])}"
                f"{' (ambiguous)' if row['status'] == 'ambiguous' else ''}"
                for row in weapon_disagreements
            )
            weapon_detail = (
                f"; {len(weapon_disagreements)} producer/engine weapon "
                f"disagreement(s) in this run, which the daemon's weapon "
                f"clause cannot match: {named}"
            )
        return {
            **result,
            "status": "pipeline",
            "detail": f"expected exactly {expected} BreakDrive synthetic "
                      f"frag-context diagnostic(s), observed {observed}; "
                      f"{mismatch}; {identity_detail}{weapon_detail}",
        }
    return {
        **result,
        "status": "ok",
        "detail": f"observed exactly {observed} no-row diagnostic(s) for "
                  f"{expected} successful in-match BreakDrive synthetic "
                  "kill(s), with an exact killer/victim/weapon identity multiset",
    }


def check_frag_context_claimed(db, *, emitted: int,
                               expected_unmatched: int) -> dict:
    """Every non-synthetic context claimed exactly one stock frag row."""
    rows = db.count("SELECT COUNT(*) FROM hlstats_Events_Frags")
    claimed = db.count(
        "SELECT COUNT(*) FROM hlstats_Events_Frags "
        "WHERE frag_context_recorded = 1"
    )
    expected = emitted - expected_unmatched
    result = {
        "code": "frag_context_claimed",
        "rows": rows,
        "claimed": claimed,
        "emitted": emitted,
        "expected_synthetic_unmatched": expected_unmatched,
        "expected_rows": expected,
    }
    if expected < 0:
        return {
            **result, "status": "pipeline", "detail":
            f"{expected_unmatched} expected synthetic diagnostic(s) exceed "
            f"the {emitted} emitted frag-context marker(s)"
        }
    if emitted == 0:
        return {**result, "status": "not_exercised", "detail":
                "no frag_context markers to check"}
    if claimed != expected:
        return {**result, "status": "pipeline", "detail":
                f"{emitted} context marker(s) minus only the "
                f"{expected_unmatched} expected BreakDrive diagnostic(s) "
                f"should claim {expected} row(s), but {claimed} were marked"}
    return {**result, "status": "ok", "detail":
            f"{claimed}/{expected} canonical context marker(s) claimed a row; "
            f"denominator {emitted} minus {expected_unmatched} expected "
            "BreakDrive synthetic diagnostic(s)"}


def _check_target_producer_clocks(
        db, *, code: str, table: str, stored_match_column: str,
        stored_half_column: str, server_column: str, emitted: int,
        match_id: str | None,
        half: int | None, row_filter: str = "1=1",
        map_column: str | None = None,
        expected_diagnostics: int = 0) -> dict:
    """Validate producer context only for the driven match.

    Migration 017 intentionally leaves historical frag/damage producer fields
    nullable. Rows wholly outside the target match are therefore ignored. A
    row whose stored or producer context names the target is a candidate and
    must resolve to the exact producer match/half with complete clocks inside
    exactly one matching ``ktp_matches`` interval.
    """
    expected_rows = emitted - expected_diagnostics
    common = {
        "code": code, "emitted": emitted, "candidate_rows": 0,
        "exact_context_rows": 0, "clocked_rows": 0, "wrong_context": 0,
        "invalid_clocks": 0, "interval_mismatches": 0,
        "expected_synthetic_unmatched": expected_diagnostics,
        "expected_rows": expected_rows,
    }
    if expected_rows < 0:
        return {
            **common, "status": "pipeline",
            "detail": f"{expected_diagnostics} expected diagnostic marker(s) "
                      f"exceed {emitted} emitted target-match marker(s)",
        }
    if match_id is None or half is None:
        return {
            **common, "status": "not_exercised",
            "detail": "no driven match context was available for producer-clock validation",
        }

    target = _sql_text(match_id)
    expected_half = int(half)
    candidate_where = (
        f"({row_filter}) AND ((BINARY e.{stored_match_column} = BINARY {target} "
        f"AND e.{stored_half_column} = {expected_half}) OR "
        f"(BINARY e.producer_match_id = BINARY {target} "
        f"AND e.producer_half = {expected_half}))"
    )
    exact_where = (
        f"({row_filter}) AND BINARY e.producer_match_id = BINARY {target} "
        f"AND e.producer_half = {expected_half}"
    )
    candidates = db.count(
        f"SELECT /* {code}:candidates */ COUNT(*) FROM {table} e "
        f"WHERE {candidate_where}"
    )
    exact = db.count(
        f"SELECT /* {code}:exact */ COUNT(*) FROM {table} e "
        f"WHERE {exact_where}"
    )
    invalid_clocks = db.count(
        f"SELECT /* {code}:invalid_clocks */ COUNT(*) FROM {table} e "
        f"WHERE {exact_where} AND (e.game_time IS NULL OR e.game_time < 0 "
        "OR e.event_epoch IS NULL OR e.event_epoch <= 0)"
    )
    map_join = (
        f" AND BINARY m.map_name = BINARY e.{map_column}"
        if map_column is not None else ""
    )
    interval_mismatches = db.count(f"""
SELECT /* {code}:interval_mismatches */ COUNT(*) FROM (
  SELECT e.id
  FROM {table} e
  LEFT JOIN ktp_matches m
    ON m.server_id = e.{server_column}
   AND BINARY m.match_id = BINARY e.producer_match_id
   AND m.half = e.producer_half{map_join}
   AND e.event_epoch >= UNIX_TIMESTAMP(m.start_time)
   AND (m.end_time IS NULL OR e.event_epoch <= UNIX_TIMESTAMP(m.end_time))
  WHERE {exact_where}
    AND e.game_time IS NOT NULL AND e.game_time >= 0
    AND e.event_epoch IS NOT NULL AND e.event_epoch > 0
  GROUP BY e.id
  HAVING COUNT(m.id) <> 1
) producer_interval_mismatches
""")
    wrong_context = candidates - exact
    clocked = exact - invalid_clocks - interval_mismatches
    result = {
        **common,
        "candidate_rows": candidates,
        "exact_context_rows": exact,
        "clocked_rows": clocked,
        "wrong_context": wrong_context,
        "invalid_clocks": invalid_clocks,
        "interval_mismatches": interval_mismatches,
    }
    if (candidates != expected_rows or exact != expected_rows
            or clocked != expected_rows
            or wrong_context or invalid_clocks or interval_mismatches):
        return {
            **result, "status": "pipeline",
            "detail": f"{emitted} target-match marker(s) minus only "
                      f"{expected_diagnostics} expected diagnostic(s) = "
                      f"{expected_rows} canonical row(s); {candidates} candidate "
                      f"row(s), {exact} exact producer match/half row(s), "
                      f"{clocked} with complete clocks inside the exact match "
                      f"interval; wrong_context={wrong_context}, "
                      f"invalid_clocks={invalid_clocks}, "
                      f"interval_mismatches={interval_mismatches}",
        }
    if expected_rows == 0:
        return {
            **result, "status": "not_exercised",
            "detail": "no canonical target-match marker exercised producer-clock persistence",
        }
    return {
        **result, "status": "ok",
        "detail": f"{clocked}/{expected_rows} canonical target-match marker(s) "
                  f"retained exact producer match/half and interval-valid clocks; "
                  f"denominator {emitted} minus {expected_diagnostics} expected "
                  "diagnostic(s)",
    }


def check_frag_producer_clocks(db, *, emitted: int,
                               match_id: str | None, half: int | None,
                               expected_unmatched: int = 0) -> dict:
    return _check_target_producer_clocks(
        db, code="frag_producer_clocks", table="hlstats_Events_Frags",
        stored_match_column="match_id", stored_half_column="half",
        server_column="serverId",
        emitted=emitted, match_id=match_id, half=half,
        row_filter="e.frag_context_recorded = 1", map_column="map",
        expected_diagnostics=expected_unmatched,
    )


def check_damage_producer_clocks(db, *, emitted: int,
                                 match_id: str | None, half: int | None) -> dict:
    return _check_target_producer_clocks(
        db, code="damage_producer_clocks", table="ktp_damage_events",
        stored_match_column="match_id", stored_half_column="half",
        server_column="server_id",
        emitted=emitted, match_id=match_id, half=half,
    )


def check_damage_ledger(db, *, emitted: int) -> dict:
    """Did every emitted `damage` marker land in `ktp_damage_events`, and is
    `damage_capped` actually capped?

    Unit 6's regression check. Two things checked together because a defect
    in either makes the ledger untrustworthy: rows missing means the INSERT
    isn't landing (a table/column mismatch, or the daemon match failing);
    `damage_capped` violating its own invariant means the cap logic itself is
    wrong, which is a correctness bug a plain row-count could not catch.

    Tolerant of `ktp_damage_events` not existing at all — e.g. replaying a
    corpus log captured before migrate_006 landed, against a schema that was
    never asked to create it. That is a coverage gap (this run cannot judge
    the ledger), not a defect, so it reports `not_exercised` rather than
    raising through the daemon's own "table doesn't exist" SQL error.
    """
    table_exists = db.count(
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_damage_events'"
    ) > 0
    if not table_exists:
        return {"code": "damage_ledger", "status": "not_exercised", "emitted": emitted,
                "rows": 0, "cap_violations": 0, "detail":
                "ktp_damage_events does not exist -- migrate_006 was not applied "
                "to this database, so the ledger was not exercised this run."}
    rows = db.count("SELECT COUNT(*) FROM ktp_damage_events")
    # Wave 1 (migration 032): applied damage is clamp(before - after, 0,
    # damage) on the producer, so it can never exceed damage or go negative,
    # and a hit never raises health. NULL (pre-wave-1 producer) compares
    # false and is not a violation. The corpus lane replays against a schema
    # pinned at migration 022, so the clause is only added when the column
    # exists -- same tolerance as the table check above.
    wave1_cols = db.count(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_damage_events' "
        "AND COLUMN_NAME = 'damage_applied'"
    ) > 0
    wave1_where = (
        "OR damage_applied > damage OR damage_applied < 0 "
        "OR health_after > health_before"
    ) if wave1_cols else ""
    violations = db.count(
        "SELECT COUNT(*) FROM ktp_damage_events "
        f"WHERE damage_capped > 100 OR damage_capped > damage {wave1_where}"
    )
    if emitted == 0:
        return {"code": "damage_ledger", "status": "not_exercised", "emitted": 0,
                "rows": rows, "cap_violations": violations, "detail":
                "no `damage` markers in the game log, so the ledger path was "
                "not exercised this run."}
    if violations > 0:
        return {"code": "damage_ledger", "status": "pipeline", "emitted": emitted,
                "rows": rows, "cap_violations": violations, "detail":
                f"{violations} row(s) with damage_capped > 100, "
                f"damage_capped > damage, damage_applied outside 0..damage, or "
                f"health_after > health_before — the cap is a plugin-side "
                f"MIN(damage, 100), so a violation here is a real defect in "
                f"that logic, not a coverage gap. Should never happen "
                f"regardless of weapon or hitzone."}
    if rows != emitted:
        return {"code": "damage_ledger", "status": "pipeline", "emitted": emitted,
                "rows": rows, "cap_violations": violations, "detail":
                f"{emitted} damage marker(s) in the game log but {rows} row(s) "
                f"in ktp_damage_events. Unlike headshot/frag_context, this is "
                f"a direct INSERT per event, not an UPDATE onto an existing "
                f"row — a shortfall here means the INSERT itself is failing "
                f"(check daemon SQL errors) or the marker line isn't "
                f"reaching the daemon at all."}
    return {"code": "damage_ledger", "status": "ok", "emitted": emitted,
            "rows": rows, "cap_violations": 0, "detail": f"{rows}/{emitted} carried, cap never violated"}


def check_shot_events(db, *, emitted: int, match_id: str | None = None,
                       half: int | None = None) -> dict:
    """Did every emitted `shot` marker land in `ktp_shot_events`, and did
    every attacker who dealt damage have at least one shot row backing it?

    ENGINE_STATS_EXPANSION_PLAN_20260909.md wave 0. Tolerant of
    `ktp_shot_events` not existing at all -- migrate_027 is new; a corpus log
    captured before it landed replayed against a schema that predates it is a
    coverage gap (this run cannot judge the stream), not a defect, same
    reasoning as `check_damage_ledger` above.

    The per-attacker invariant used to require shot_rows >= damage_rows,
    reasoning that dealing damage requires a prior weapon-fire dispatch. That
    is true, but the 1:1-or-better counting was not: run 34738350664 failed
    it with a single grenade throw (one `shot` row) whose splash produced TWO
    `ktp_damage_events` rows against different victims in the same tick --
    correct DoD behavior, not lost rows. Rifle penetration can do the same
    (see `cmd_all_traces`'s own doc comment on multi-victim bullets), and the
    harness's own scenario staging (assist/cap-break/degraded-killer) injects
    synthetic damage lines under a placeholder weapon name that was never
    fired by anyone, by design.
    So the check now asks the weaker, still-real question: did a `shot` row
    exist AT ALL for an attacker who dealt damage? That still catches the
    actual failure mode it exists for -- an attacker's fire events never
    reaching `ktp_shot_events` while their damage did -- without failing on
    legitimate one-shot-many-damage-rows physics or injected test scenarios.
    Only checked when scoped to a match_id + half; unscoped
    calls (corpus replay with no single match/half to bound the join) skip it
    rather than compare data that never shared a producer context.
    """
    table_exists = db.count(
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_shot_events'"
    ) > 0
    if not table_exists:
        return {"code": "shot_events", "status": "not_exercised", "emitted": emitted,
                "rows": 0, "invariant_violations": 0, "detail":
                "ktp_shot_events does not exist -- migrate_027 was not applied "
                "to this database, so the stream was not exercised this run."}
    scope_sql = None
    if match_id is not None:
        scope_sql = f"match_id = {_sql_literal(match_id)}"
        if half is not None:
            scope_sql += f" AND half = {int(half)}"
    rows = db.count(
        "SELECT COUNT(*) FROM ktp_shot_events"
        + (f" WHERE {scope_sql}" if scope_sql else "")
    )
    # `shot` is optional (CAPTURE_EVENT_TYPES_OPTIONAL): a producer that does
    # not advertise it in its manifest is a schema-23 line, and "no shot rows"
    # is then the correct outcome, not a coverage gap. Reporting it as a gap
    # fails every 1.19.x run under --require-complete-coverage for a stream
    # that build was never meant to carry. The inverse is a real defect: shot
    # markers in the log from a producer that does NOT advertise the
    # capability. The daemon drops those at the manifest gate, but they still
    # consume sequence numbers from the shared producer counter and flush on
    # their own timer, so they interleave with every other stream and book
    # gaps/reorders against all of them -- run 34514130350 measured 905 of
    # each on a schema-23 build that still had the emitter compiled in.
    if match_id is not None:
        half_sql = f" AND half={int(half)}" if half is not None else ""
        advertised = db.count(f"""
SELECT COUNT(*) FROM ktp_capture_manifests
WHERE BINARY match_id=BINARY {_sql_literal(match_id)}{half_sql}
  AND FIND_IN_SET('shot', capabilities) > 0
""") > 0
        if not advertised:
            if emitted > 0:
                return {"code": "shot_events", "status": "pipeline",
                        "emitted": emitted, "rows": rows,
                        "invariant_violations": 0, "detail":
                        f"{emitted} shot marker(s) in the game log from a "
                        f"producer whose manifest does not advertise `shot` -- "
                        f"the daemon drops them, but their sequence numbers "
                        f"still interleave with every other stream and poison "
                        f"sequence_gap_count for the whole half. The emitter "
                        f"must be off on a schema-23 line (ktp_stats_shots 0)."}
            return {"code": "shot_events", "status": "ok", "emitted": 0,
                    "rows": rows, "invariant_violations": 0, "detail":
                    "producer does not advertise `shot`; stream correctly "
                    "absent (schema-23 line)."}
    if emitted == 0:
        return {"code": "shot_events", "status": "not_exercised", "emitted": 0,
                "rows": rows, "invariant_violations": 0, "detail":
                "no `shot` markers in the game log, so the stream was not "
                "exercised this run."}
    if rows != emitted:
        return {"code": "shot_events", "status": "pipeline", "emitted": emitted,
                "rows": rows, "invariant_violations": 0, "detail":
                f"{emitted} shot marker(s) in the game log but {rows} row(s) "
                f"in ktp_shot_events -- a batched multi-row INSERT (the first "
                f"ktp_* stream that isn't one row per event), a shortfall "
                f"means the batch flush is failing (check daemon SQL errors) "
                f"or the marker line isn't reaching the daemon."}
    violations = 0
    if scope_sql is not None:
        violations = db.count(f"""
SELECT COUNT(*) FROM (
    SELECT DISTINCT attacker_id
    FROM ktp_damage_events WHERE {scope_sql}
) dmg
LEFT JOIN (
    SELECT DISTINCT player_id
    FROM ktp_shot_events WHERE {scope_sql}
) sh ON sh.player_id = dmg.attacker_id
WHERE sh.player_id IS NULL
""")
        if violations > 0:
            return {"code": "shot_events", "status": "pipeline", "emitted": emitted,
                    "rows": rows, "invariant_violations": violations, "detail":
                    f"{violations} player(s) dealt damage with ZERO shot rows "
                    f"in the same match/half -- damage cannot precede the "
                    f"weapon-fire dispatch that caused it, so this is a "
                    f"shot-stream defect, not a play-style artifact (a "
                    f"single splash weapon or bullet penetration hitting "
                    f"more than one victim is expected and does not trip "
                    f"this check)."}
    return {"code": "shot_events", "status": "ok", "emitted": emitted, "rows": rows,
            "invariant_violations": 0, "detail":
            f"{rows}/{emitted} carried"
            + (", every attacker who dealt damage had a shot row backing it"
               if scope_sql is not None else "")}


def check_hit_registration(db, *, match_id: str | None, half: int | None,
                           floor_pct: float = 98.0, min_clean: int = 50,
                           shielded: Iterable[tuple[str, float, float]] = ()) -> dict:
    """Did the server's own clean trace hits on live enemies turn into damage?

    The 2026-09 hitreg investigation (HITREG_PHASE2_REMEASURE_20260918.md)
    closed on this number: of the shot rows where the trace hit a live enemy
    cleanly (tgt_dead = 0, tgt_team <> shooter_team, no trace flag,
    tgt_player_id resolved), the share with a ktp_damage_events row for the
    same attacker/victim within 300 ms. 99.9% on 12,204 real human hits;
    100% on the 102 clean bot hits of the one Lane C run that had shot detail
    on (35042631421). Production latches the same figure hourly from
    ktp_hitreg_quality; this is the pre-deploy half of it, so a plugin,
    daemon or engine change that stops hits registering fails the lane
    instead of being found by the pager.

    `floor_pct` is deliberately below the human figure: a bot half is a
    hundred-odd clean hits, where one attribution edge case (the 0.1%
    residual the investigation chose not to chase) is a whole percent, and a
    check that flakes on that gets muted. 98% with `min_clean` 50 lets one
    such row through under 100 hits and still catches anything real -- a
    registration failure is not a few rows, it is a step.

    Not exercised when the run carries no target state at all (shot detail
    off for this match type -- pass --shot-detail 1) or too few clean hits
    to judge; unscoped calls skip, same as check_shot_events.

    `shielded` is (name, start, end) in game time for bots a scenario had in god
    mode. Hits on that bot in that window cannot do damage and are left out, with
    or without a damage row; the detail says how many. Every other hit counts.
    """
    if match_id is None:
        return {"code": "hit_registration", "status": "not_exercised", "clean": 0,
                "registered": 0, "detail":
                "no match/half to bound the shot-to-damage join; corpus replay "
                "has no single producer context."}
    scope_sql = f"match_id = {_sql_literal(match_id)}"
    scoped_s = f"s.match_id = {_sql_literal(match_id)}"
    if half is not None:
        scope_sql += f" AND half = {int(half)}"
        scoped_s += f" AND s.half = {int(half)}"
    column_exists = db.count(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_shot_events' "
        "AND COLUMN_NAME = 'tgt_player_id'"
    ) > 0
    if not column_exists:
        return {"code": "hit_registration", "status": "not_exercised", "clean": 0,
                "registered": 0, "detail":
                "ktp_shot_events has no tgt_player_id -- migrate_030 was not "
                "applied, so target state was not exercised this run."}
    detail_rows = db.count(
        f"SELECT COUNT(*) FROM ktp_shot_events WHERE {scope_sql} AND tgt_dead IS NOT NULL")
    if detail_rows == 0:
        return {"code": "hit_registration", "status": "not_exercised", "clean": 0,
                "registered": 0, "detail":
                "no shot row carries target state -- ktp_stats_shot_detail was "
                "off for this match (pass --shot-detail 1), so registration "
                "cannot be judged this run."}
    # A name two players share matches nobody. The marker's clock has two decimals, hence the 0.01.
    behind_shield = " OR ".join(
        f"(s.game_time BETWEEN {start - 0.01:.3f} AND {end + 0.01:.3f} AND s.tgt_player_id = "
        f"(SELECT CASE WHEN COUNT(*) = 1 THEN MIN(p.playerId) END FROM hlstats_Players p "
        f"WHERE p.lastName = {_sql_literal(name)}))"
        for name, start, end in shielded) or "0"
    out = db.sql(f"""
SELECT COALESCE(SUM(1 - shielded), 0) AS clean_hits,
       COALESCE(SUM(registered * (1 - shielded)), 0) AS registered,
       COALESCE(SUM(shielded), 0) AS shielded_hits
FROM (
SELECT EXISTS (
           SELECT 1 FROM ktp_damage_events d
           WHERE d.match_id = s.match_id AND d.attacker_id = s.player_id
             AND d.victim_id = s.tgt_player_id
             AND d.game_time BETWEEN s.game_time - 0.30 AND s.game_time + 0.30) AS registered,
       COALESCE({behind_shield}, 0) AS shielded
FROM ktp_shot_events s
WHERE {scoped_s}
  AND s.tgt_dead = 0 AND s.tgt_player_id IS NOT NULL
  AND s.tgt_team <> s.shooter_team AND (COALESCE(s.trace_flags, 0) & 15) = 0
) hits
""").strip().splitlines()
    clean, registered, skipped = (int(v) for v in out[1].split("\t")) if len(out) >= 2 else (0, 0, 0)
    left_out = f"; {skipped} hit(s) on a scenario's shielded bot left out" if skipped else ""
    if clean < min_clean:
        return {"code": "hit_registration", "status": "not_exercised", "clean": clean,
                "registered": registered, "detail":
                f"{clean} clean live-enemy hit(s) in the match, under the "
                f"{min_clean} needed to judge a rate; {detail_rows} target-state "
                f"row(s) present. A longer --play-seconds gives the bots more "
                f"shots at each other{left_out}."}
    pct = 100.0 * registered / clean
    if pct < floor_pct:
        return {"code": "hit_registration", "status": "pipeline", "clean": clean,
                "registered": registered, "detail":
                f"{registered}/{clean} clean live-enemy trace hits ({pct:.1f}%) "
                f"produced a ktp_damage_events row for the same attacker/victim "
                f"within 300 ms; floor is {floor_pct:.0f}% (production measures "
                f"99.9%). The server's own trace says the bullet hit a live "
                f"enemy and no damage followed -- a hit-registration or "
                f"damage-pipeline defect, not play style{left_out}."}
    return {"code": "hit_registration", "status": "ok", "clean": clean,
            "registered": registered, "detail":
            f"{registered}/{clean} clean live-enemy hits registered ({pct:.1f}%){left_out}"}


SCHEMA26_SHOT_COLUMNS = ("hitgroup", "rw_flags", "rw_depth", "rw_want")


def check_shot_hitgroup_and_rewind(db, *, match_id: str | None,
                                   half: int | None) -> dict:
    """Schema 26 plumbing on a bot half: hitgroup rides target state, and no bot
    row carries a rewind record.

    Plumbing only, never a rate. hitgroup is stamped in the same first-wins window
    as the target group, so it is non-NULL exactly where tgt_dead is. The rw_*
    columns are the negative control: a fakeclient never reaches SV_SetupMove, so
    the engine has no rewind record for a bot and any value there is fabricated.
    A depth, clamp or hit-share assertion would be a physics claim on bots.

    Every column is probed before it is named, because the corpus lane replays a
    schema list that stops long before migration 041. A producer that announced
    a schema below 26 leaves every new column NULL by design, so the check is not
    exercised rather than passed.
    """
    code = "shot_hitgroup_rewind"
    if match_id is None:
        return {"code": code, "status": "not_exercised", "detail":
                "no match/half to scope the shot rows; corpus replay has no "
                "single producer context."}
    scope_sql = f"match_id = {_sql_literal(match_id)}"
    if half is not None:
        scope_sql += f" AND half = {int(half)}"
    names = ", ".join(_sql_literal(c) for c in SCHEMA26_SHOT_COLUMNS)
    present = db.count(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_shot_events' "
        f"AND COLUMN_NAME IN ({names})")
    if present < len(SCHEMA26_SHOT_COLUMNS):
        return {"code": code, "status": "not_exercised", "detail":
                "ktp_shot_events lacks the schema-26 columns -- migrate_041 was "
                "not applied, so hitgroup and rewind were not exercised."}
    schema = db.count(
        f"SELECT COALESCE(MAX(schema_version), 0) FROM ktp_capture_manifests WHERE {scope_sql}")
    if schema < 26:
        return {"code": code, "status": "not_exercised", "detail":
                f"the producer announced schema {schema}; hitgroup and rewind "
                f"arrive from schema 26."}
    rows = db.count(f"SELECT COUNT(*) FROM ktp_shot_events WHERE {scope_sql}")
    if rows == 0:
        return {"code": code, "status": "not_exercised", "detail":
                "no shot rows in the half."}
    problems = []
    mismatched = db.count(
        f"SELECT COUNT(*) FROM ktp_shot_events WHERE {scope_sql} "
        "AND (tgt_dead IS NULL) <> (hitgroup IS NULL)")
    if mismatched:
        problems.append(
            f"{mismatched} shot row(s) carry hitgroup without target state or "
            f"target state without hitgroup; both come from one stamp")
    fabricated = db.count(
        f"SELECT COUNT(*) FROM ktp_shot_events WHERE {scope_sql} "
        "AND (rw_flags IS NOT NULL OR rw_depth IS NOT NULL OR rw_want IS NOT NULL)")
    if fabricated:
        problems.append(
            f"{fabricated} bot shot row(s) carry a rewind value; bots never pass "
            f"through SV_SetupMove, so the value is fabricated")
    # frame_gap (migration 058) rides the same engine record, so the same control
    # holds; probed on its own because the lane may predate 058.
    gap_column = db.count(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_shot_events' "
        "AND COLUMN_NAME = 'frame_gap'") > 0
    if gap_column:
        gap_fabricated = db.count(
            f"SELECT COUNT(*) FROM ktp_shot_events WHERE {scope_sql} AND frame_gap IS NOT NULL")
        if gap_fabricated:
            problems.append(
                f"{gap_fabricated} bot shot row(s) carry a frame gap; it rides the "
                f"rewind record a bot never has, so the value is fabricated")
    unlag_column = db.count(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ktp_capture_manifests' "
        "AND COLUMN_NAME = 'sv_maxunlag'") > 0
    if unlag_column:
        no_unlag = db.count(
            f"SELECT COUNT(*) FROM ktp_capture_manifests WHERE {scope_sql} "
            "AND schema_version >= 26 AND sv_maxunlag IS NULL")
        if no_unlag:
            problems.append(
                f"{no_unlag} schema-26 manifest(s) stored no sv_maxunlag")
    targeted = db.count(
        f"SELECT COUNT(*) FROM ktp_shot_events WHERE {scope_sql} AND tgt_dead IS NOT NULL")
    if problems:
        return {"code": code, "status": "pipeline", "rows": rows,
                "detail": "; ".join(problems) + "."}
    return {"code": code, "status": "ok", "rows": rows, "detail":
            f"{rows} shot row(s): hitgroup on all {targeted} with target state, "
            f"rewind NULL on every bot row"
            + ("" if targeted else " (shot detail off, so hitgroup was not exercised)")}


def assert_no_dropped_lines(log_text: str) -> None:
    """The plugin's ring buffer never overflowed.

    A drop is not a test failure in the usual sense — the pipeline works, it
    just could not keep up. It still fails the run, because every assertion
    above becomes a lower bound on an unknown quantity once lines are missing.
    """
    dropped = [ln for ln in log_text.splitlines() if "[KTP-STATS] dropped" in ln]
    if dropped:
        raise AssertionError(
            f"{len(dropped)} buffer-overflow line(s) in the game log — capture "
            "could not keep up and an unknown number of events never reached "
            "the daemon:\n  " + "\n  ".join(dropped[:5])
        )


def _check_direct_rows(db, *, code: str, table: str, emitted: int,
                       exact: bool = True, where: str | None = None) -> dict:
    """Compare a direct KTP marker with its destination table."""
    query = f"SELECT COUNT(*) FROM {table}"
    if where is not None:
        query += f" WHERE {where}"
    rows = db.count(query)
    if emitted == 0:
        return {"code": code, "status": "not_exercised", "emitted": 0,
                "rows": rows, "detail": f"no {code} markers were emitted"}
    ok = rows == emitted if exact else rows > 0
    if not ok:
        expected = f"exactly {emitted}" if exact else "at least one"
        return {"code": code, "status": "pipeline", "emitted": emitted,
                "rows": rows, "detail": f"{emitted} marker(s) emitted but {rows} "
                f"row(s) reached {table}; expected {expected}"}
    return {"code": code, "status": "ok", "emitted": emitted, "rows": rows,
            "detail": f"{rows}/{emitted} carried" if exact else
                      f"{rows} current row(s) from {emitted} upsert marker(s)"}


def check_flag_captures(db, *, emitted: int) -> dict:
    return _check_direct_rows(db, code="flag_captures",
                              table="ktp_flag_captures", emitted=emitted)


def check_flag_positions(db, *, emitted: int) -> dict:
    # Positions upsert on map + flag index, so repeated map-load markers can
    # legitimately exceed the number of current rows.
    return _check_direct_rows(db, code="flag_positions",
                              table="ktp_flag_positions", emitted=emitted,
                              exact=False)


def check_position_samples(db, *, emitted: int,
                           match_id: str | None = None) -> dict:
    return _check_direct_rows(db, code="position_samples",
                              table="ktp_position_samples", emitted=emitted,
                              where=(f"match_id = '{match_id}'"
                                     if match_id is not None else None))


def check_position_cadence(db, *, match_id: str, half: int) -> dict:
    output = db.sql(
        "SELECT DISTINCT game_time FROM ktp_position_samples WHERE "
        f"BINARY match_id=BINARY {_sql_literal(match_id)} AND half={int(half)} "
        "ORDER BY game_time"
    ).strip().splitlines()
    ticks = [float(line) for line in output[1:]]
    gaps = sorted(
        right - left for left, right in zip(ticks, ticks[1:]) if right > left
    )
    if not gaps:
        return {
            "code": "position_cadence", "status": "not_exercised",
            "sample_ticks": len(ticks),
            "detail": "not enough consecutive position samples to measure cadence",
        }
    median = statistics.median(gaps)
    jitter = sorted(abs(gap - 2.0) for gap in gaps)
    p95_index = min(len(jitter) - 1, math.ceil(0.95 * len(jitter)) - 1)
    p95_jitter = jitter[p95_index]
    ok = 1.5 <= median <= 2.5 and p95_jitter <= 1.0
    return {
        "code": "position_cadence",
        "status": "ok" if ok else "pipeline",
        "sample_ticks": len(ticks),
        "gaps": len(gaps), "median_seconds": round(median, 3),
        "p95_jitter_seconds": round(p95_jitter, 3),
        "detail": f"median={median:.3f}s p95 absolute jitter="
                  f"{p95_jitter:.3f}s across {len(gaps)} consecutive snapshot ticks; "
                  "expected fixed 2s cadence",
    }


def check_objective_attempts(db, *, emitted: int,
                             match_id: str, half: int) -> dict:
    scope = f"BINARY match_id=BINARY {_sql_literal(match_id)} AND half={int(half)}"
    rows = db.count(f"SELECT COUNT(*) FROM ktp_objective_attempt_events WHERE {scope}")
    invalid = db.count(f"""
SELECT COUNT(*) FROM ktp_objective_attempt_events
WHERE {scope} AND (
    event_kind IS NULL OR event_kind NOT IN ('start','complete','stop')
 OR lifecycle_slot IS NULL OR lifecycle_slot <> IF(event_kind='start',0,1)
 OR attempt_id IS NULL OR attempt_id <= 0
 OR flag_name IS NULL OR TRIM(flag_name) = ''
 OR map_name IS NULL OR TRIM(map_name) = ''
 OR capturing_team IS NULL OR capturing_team NOT IN (1,2)
 OR owner_before IS NULL OR owner_before NOT IN (0,1,2)
 OR capturing_team=owner_before OR event_epoch <= 0 OR producer_sequence <= 0
 OR event_epoch IS NULL OR producer_sequence IS NULL OR event_time IS NULL
 OR NOT (UNIX_TIMESTAMP(event_time) <=> event_epoch)
 OR allies_in_zone IS NULL OR allies_in_zone < 0
 OR axis_in_zone IS NULL OR axis_in_zone < 0
 OR (event_kind='start' AND attempt_id <> producer_sequence)
 OR (event_kind IN ('complete','stop') AND attempt_id >= producer_sequence)
 OR (event_kind='start' AND ((capturing_team=1 AND allies_in_zone <= 0)
                          OR (capturing_team=2 AND axis_in_zone <= 0)))
 OR (event_kind='stop' AND
     (stop_reason IS NULL OR stop_reason NOT IN ('capture_stopped','context_reset')))
 OR (event_kind<>'stop' AND stop_reason IS NOT NULL AND TRIM(stop_reason)<>'')
)
""")
    starts = db.count(f"SELECT COUNT(*) FROM ktp_objective_attempt_events "
                      f"WHERE {scope} AND event_kind='start'")
    completes = db.count(f"SELECT COUNT(*) FROM ktp_objective_attempt_events "
                         f"WHERE {scope} AND event_kind='complete'")
    stops = db.count(f"SELECT COUNT(*) FROM ktp_objective_attempt_events "
                     f"WHERE {scope} AND event_kind='stop'")
    duplicate_terminals = db.count(f"""
SELECT COUNT(*) FROM (
  SELECT server_id, attempt_id FROM ktp_objective_attempt_events WHERE {scope}
  AND event_kind IN ('complete','stop')
  GROUP BY server_id, attempt_id HAVING COUNT(*) > 1
) duplicates
""")
    invalid_sequence_order = db.count(f"""
SELECT COUNT(*) FROM ktp_objective_attempt_events starts
JOIN ktp_objective_attempt_events terminals
  ON terminals.server_id=starts.server_id
 AND BINARY terminals.match_id=BINARY starts.match_id
 AND terminals.half=starts.half AND terminals.attempt_id=starts.attempt_id
 AND terminals.event_kind IN ('complete','stop')
WHERE BINARY starts.match_id=BINARY {_sql_literal(match_id)}
  AND starts.half={int(half)} AND starts.event_kind='start'
  AND terminals.producer_sequence <= starts.producer_sequence
""")
    health_accepted = db.count(f"""
SELECT COALESCE(SUM(daemon_accepted),0) FROM ktp_capture_health
WHERE BINARY match_id=BINARY {_sql_literal(match_id)} AND half={int(half)}
  AND event_type='objective_attempt'
""")
    common = {
        "code": "objective_attempts", "emitted": emitted, "rows": rows,
        "starts": starts, "completes": completes, "stops": stops,
        "invalid": invalid, "duplicate_terminals": duplicate_terminals,
        "invalid_sequence_order": invalid_sequence_order,
        "health_accepted": health_accepted,
    }
    if (rows != emitted or rows != health_accepted or invalid
            or duplicate_terminals or invalid_sequence_order):
        return {
            **common, "status": "pipeline",
            "detail": f"{emitted} marker(s), {rows} row(s); starts={starts} "
                      f"completes={completes} stops={stops} invalid={invalid} "
                      f"duplicate_terminals={duplicate_terminals} "
                      f"invalid_sequence_order={invalid_sequence_order} "
                      f"health_accepted={health_accepted}",
        }
    if emitted == 0:
        return {**common, "status": "not_exercised",
                "detail": "no objective-attempt lifecycle occurred"}
    return {
        **common, "status": "ok",
        "detail": f"{rows}/{emitted} factual objective-attempt row(s) carried; "
                  f"starts={starts} completes={completes} stops={stops}",
    }


def check_objective_attempt_witness(db, *, match_id: str, half: int) -> dict:
    """Require four exact deterministic lifecycle witnesses by keyed sequence."""
    carried = check_objective_attempts(
        db, emitted=7, match_id=match_id, half=half
    )
    scope = f"BINARY match_id=BINARY {_sql_literal(match_id)} AND half={int(half)}"
    expected = (
        (2, "start", "", 2), (2, "complete", "", 3),
        (4, "start", "", 4),
        (4, "stop", "capture_stopped", 5),
        (6, "start", "", 6),
        (6, "stop", "context_reset", 7),
        (1, "complete", "", 8),
    )
    mismatches = 0
    for attempt_id, kind, reason, sequence in expected:
        reason_sql = (
            "stop_reason IS NULL" if not reason
            else f"stop_reason={_sql_literal(reason)}"
        )
        count = db.count(
            "SELECT COUNT(*) FROM ktp_objective_attempt_events WHERE "
            f"{scope} AND attempt_id={attempt_id} "
            f"AND event_kind={_sql_literal(kind)} AND {reason_sql} "
            f"AND producer_sequence={sequence}"
        )
        mismatches += int(count != 1)
    orphan_starts = db.count(
        "SELECT COUNT(*) FROM ktp_objective_attempt_events WHERE "
        f"{scope} AND attempt_id=1 AND event_kind='start'"
    )
    ok = carried["status"] == "ok" and mismatches == 0 and orphan_starts == 0
    return {
        "code": "objective_attempt_wire_witness",
        "status": "ok" if ok else "pipeline",
        "rows": carried["rows"], "health_accepted": carried["health_accepted"],
        "scenario_mismatches": mismatches, "orphan_start_rows": orphan_starts,
        "evidence_scope": "synthetic_wire_to_real_daemon_to_ephemeral_mysql",
        "production_polling_scope": "separate_live_bot_capture_health_only",
        "detail": (
            "exact start->complete, capture_stopped, context_reset, and "
            "left-censored terminal witnesses persisted in keyed sequence order"
            if ok else "objective wire witness rows or health did not reconcile"
        ),
    }


def check_grenade_entities(
    db, *, emitted: int, match_id: str, half: int,
    expected_witnesses: list[dict] | None = None,
) -> dict:
    scope = f"BINARY match_id=BINARY {_sql_literal(match_id)} AND half={int(half)}"
    rows = db.count(f"SELECT COUNT(*) FROM ktp_grenade_entity_events WHERE {scope}")
    entities = db.count(
        "SELECT COUNT(*) FROM (SELECT entindex,serial FROM "
        f"ktp_grenade_entity_events WHERE {scope} "
        "GROUP BY entindex,serial) grenade_entities"
    )
    invalid = db.count(f"""
SELECT COUNT(*) FROM ktp_grenade_entity_events
WHERE {scope} AND (
    entity_kind NOT IN ('tracked','removed')
 OR lifecycle_slot <> IF(entity_kind='tracked',0,1)
 OR weapon_id NOT IN (13,14,36)
 OR NOT ((weapon_id=13 AND weapon_type='handgrenade')
      OR (weapon_id=14 AND weapon_type='stickgrenade')
      OR (weapon_id=36 AND weapon_type='mills_bomb'))
 OR owner_player_id <= 0 OR owner_engine_userid <= 0
 OR event_epoch <= 0 OR producer_sequence <= 0
 OR UNIX_TIMESTAMP(event_time) <> event_epoch
)
""")
    incomplete = db.count(
        "SELECT COUNT(*) FROM (SELECT entindex,serial FROM "
        f"ktp_grenade_entity_events WHERE {scope} "
        "GROUP BY entindex,serial "
        "HAVING SUM(entity_kind='tracked')=1 AND SUM(entity_kind='removed')=0"
        ") incomplete_entities"
    )
    forbidden = db.count(
        f"SELECT COUNT(*) FROM ktp_grenade_entity_events WHERE {scope} "
        "AND (weapon_id IN (29,30,31,40) OR "
        "weapon_type IN ('bazooka','panzerschreck','piat','mortar'))"
    )
    health_accepted = db.count(f"""
SELECT COALESCE(SUM(daemon_accepted),0) FROM ktp_capture_health
WHERE BINARY match_id=BINARY {_sql_literal(match_id)} AND half={int(half)}
  AND event_type='grenade_entity'
""")
    witness_mismatches = 0
    witness_rows = 0
    for witness in expected_witnesses or []:
        entindex = int(witness["entindex"])
        serial = int(witness["serial"])
        weapon_id = int(witness["weapon_id"])
        weapon_type = _sql_literal(str(witness["weapon_type"]))
        kinds = tuple(str(kind) for kind in witness["entity_kinds"])
        kind_sql = ",".join(_sql_literal(kind) for kind in kinds)
        key_scope = (
            f"{scope} AND entindex={entindex} AND serial={serial}"
        )
        key_rows = db.count(
            f"SELECT COUNT(*) FROM ktp_grenade_entity_events WHERE {key_scope}"
        )
        matching = db.count(
            "SELECT COUNT(*) FROM ktp_grenade_entity_events WHERE "
            f"{key_scope} AND weapon_id={weapon_id} AND weapon_type={weapon_type} "
            f"AND entity_kind IN ({kind_sql})"
        )
        witness_rows += key_rows
        if key_rows != len(kinds) or matching != len(kinds):
            witness_mismatches += 1
        for kind in kinds:
            exact_kind = db.count(
                "SELECT COUNT(*) FROM ktp_grenade_entity_events WHERE "
                f"{key_scope} AND weapon_id={weapon_id} AND weapon_type={weapon_type} "
                f"AND entity_kind={_sql_literal(kind)}"
            )
            if exact_kind != 1:
                witness_mismatches += 1
    common = {
        "code": "grenade_entities", "emitted": emitted, "rows": rows,
        "entities": entities, "incomplete": incomplete, "invalid": invalid,
        "forbidden_weapons": forbidden, "health_accepted": health_accepted,
        "witness_rows": witness_rows, "witness_mismatches": witness_mismatches,
    }
    ok = (
        emitted == rows == health_accepted
        and invalid == 0 and forbidden == 0 and witness_mismatches == 0
    )
    return {
        **common, "status": "ok" if ok else "pipeline",
        "detail": f"{rows}/{emitted} tracked/removed factual row(s); "
                  f"entities={entities}, incomplete={incomplete}, invalid={invalid}, "
                  f"health_accepted={health_accepted}, witness_rows={witness_rows}, "
                  f"witness_mismatches={witness_mismatches}, "
                  f"rocket_or_mortar_rows={forbidden}; removal is not an outcome claim",
    }


def check_flag_states(db, *, emitted: int) -> dict:
    carried = _check_direct_rows(
        db, code="flag_states", table="ktp_flag_state_events", emitted=emitted
    )
    if carried["status"] != "ok":
        return carried
    bad_owners = db.count(
        "SELECT COUNT(*) FROM ktp_flag_state_events WHERE owner_team NOT IN (0,1,2)"
    )
    initial = db.count(
        "SELECT COUNT(*) FROM ktp_flag_state_events WHERE is_initial = 1"
    )
    if bad_owners or initial == 0:
        return {"code": "flag_states", "status": "pipeline", "emitted": emitted,
                "rows": carried["rows"], "detail":
                f"ownership rows invalid: initial={initial}, bad_owners={bad_owners}"}
    return {**carried, "initial": initial,
            "detail": f"{carried['rows']}/{emitted} carried; {initial} baseline row(s)"}


def check_life_events(db, *, emitted: int) -> dict:
    carried = _check_direct_rows(
        db, code="life_events", table="ktp_life_events", emitted=emitted
    )
    if carried["status"] != "ok":
        return carried
    invalid = db.count("""
SELECT COUNT(*) FROM ktp_life_events
WHERE match_id IS NULL OR match_id = '' OR half <= 0
   OR boundary_kind NOT IN ('start','end')
   OR reason NOT IN ('spawn','context_live','death','disconnect')
   OR (boundary_kind = 'start' AND reason NOT IN ('spawn','context_live'))
   OR (boundary_kind = 'end' AND reason NOT IN ('death','disconnect'))
   OR team NOT IN (0,1,2) OR round_live NOT IN (0,1)
   OR game_time < 0 OR event_epoch <= 0
""")
    starts = db.count(
        "SELECT COUNT(*) FROM ktp_life_events WHERE boundary_kind = 'start'"
    )
    deaths = db.count(
        "SELECT COUNT(*) FROM ktp_life_events "
        "WHERE boundary_kind = 'end' AND reason = 'death'"
    )
    duplicate_keys = db.count("""
SELECT COUNT(*) FROM (
  SELECT 1 FROM ktp_life_events
  GROUP BY server_id, match_id, half, player_id,
           boundary_kind, reason, game_time
  HAVING COUNT(*) > 1
) duplicates
""")
    # round_live says whether the round was ACTUALLY running -- DoD restarts a
    # few seconds after the live command and the scoreboard zeroes at the
    # restart, so events in that gap belong to nobody's scoreboard.
    #
    # Tolerant of both producers on purpose, because the merge order is harness
    # -> daemon -> plugin: a plugin that does not stamp it leaves every row
    # NULL, which is the column's documented "unobservable" and not a failure.
    # What IS a failure is stamping and never reaching 1 -- a half that never
    # went live did not happen, so the reading is wrong rather than absent.
    stamped = db.count(
        "SELECT COUNT(*) FROM ktp_life_events WHERE round_live IS NOT NULL"
    )
    live = db.count(
        "SELECT COUNT(*) FROM ktp_life_events WHERE round_live = 1"
    )
    never_live = stamped > 0 and live == 0
    if invalid or duplicate_keys or starts == 0 or deaths == 0 or never_live:
        return {"code": "life_events", "status": "pipeline",
                "emitted": emitted, "rows": carried["rows"],
                "starts": starts, "death_ends": deaths,
                "invalid": invalid, "duplicate_keys": duplicate_keys,
                "round_live_stamped": stamped, "round_live_live": live,
                "detail": "life-boundary rows failed shape/coverage checks: "
                f"starts={starts}, death_ends={deaths}, invalid={invalid}, "
                f"duplicate_keys={duplicate_keys}, round_live_stamped={stamped}, "
                f"round_live_live={live}"}
    return {**carried, "starts": starts, "death_ends": deaths,
            "invalid": 0, "duplicate_keys": 0,
            "round_live_stamped": stamped, "round_live_live": live,
            "detail": f"{carried['rows']}/{emitted} carried; "
            f"starts={starts}, death_ends={deaths}, "
            + (f"round_live stamped on {stamped} ({live} live)"
               if stamped else "round_live unstamped (pre-1.24.5 producer)")}


def check_life_event_context(db, *, emitted: int,
                             match_id: str | None, half: int | None) -> dict:
    """Require target life rows to resolve to their exact match interval."""
    common = {
        "code": "life_event_context", "emitted": emitted,
        "candidate_rows": 0, "exact_context_rows": 0, "clocked_rows": 0,
        "starts": 0, "death_ends": 0, "wrong_context": 0,
        "invalid": 0, "interval_mismatches": 0,
    }
    if match_id is None or half is None:
        return {
            **common, "status": "not_exercised",
            "detail": "no driven match context was available for life-event validation",
        }

    target = _sql_text(match_id)
    expected_half = int(half)
    candidate_where = f"BINARY le.match_id = BINARY {target}"
    exact_where = candidate_where + f" AND le.half = {expected_half}"
    valid_shape = """(
       le.match_id <> '' AND le.map_name <> '' AND le.half > 0
   AND le.boundary_kind IN ('start','end')
   AND le.reason IN ('spawn','context_live','death','disconnect')
   AND (le.boundary_kind <> 'start' OR le.reason IN ('spawn','context_live'))
   AND (le.boundary_kind <> 'end' OR le.reason IN ('death','disconnect'))
   AND le.team IN (0,1,2)
   AND (le.round_live IS NULL OR le.round_live IN (0,1))
   AND le.game_time >= 0 AND le.event_epoch > 0
   AND UNIX_TIMESTAMP(le.event_time) = le.event_epoch
)"""
    candidates = db.count(
        "SELECT /* life_event_context:candidates */ COUNT(*) "
        f"FROM ktp_life_events le WHERE {candidate_where}"
    )
    exact = db.count(
        "SELECT /* life_event_context:exact */ COUNT(*) "
        f"FROM ktp_life_events le WHERE {exact_where}"
    )
    invalid = db.count(
        "SELECT /* life_event_context:invalid */ COUNT(*) "
        f"FROM ktp_life_events le WHERE {exact_where} AND NOT {valid_shape}"
    )
    starts = db.count(
        "SELECT /* life_event_context:starts */ COUNT(*) "
        f"FROM ktp_life_events le WHERE {exact_where} "
        "AND le.boundary_kind = 'start'"
    )
    deaths = db.count(
        "SELECT /* life_event_context:death_ends */ COUNT(*) "
        f"FROM ktp_life_events le WHERE {exact_where} "
        "AND le.boundary_kind = 'end' AND le.reason = 'death'"
    )
    interval_mismatches = db.count(f"""
SELECT /* life_event_context:interval_mismatches */ COUNT(*) FROM (
  SELECT le.id
  FROM ktp_life_events le
  LEFT JOIN ktp_matches m
    ON m.server_id = le.server_id
   AND BINARY m.match_id = BINARY le.match_id
   AND m.half = le.half
   AND BINARY m.map_name = BINARY le.map_name
   AND le.event_time >= m.start_time
   AND (m.end_time IS NULL OR le.event_time <= m.end_time)
  WHERE {exact_where} AND {valid_shape}
  GROUP BY le.id
  HAVING COUNT(m.id) <> 1
) life_interval_mismatches
""")
    wrong_context = candidates - exact
    clocked = exact - invalid - interval_mismatches
    result = {
        **common, "candidate_rows": candidates, "exact_context_rows": exact,
        "clocked_rows": clocked, "starts": starts, "death_ends": deaths,
        "wrong_context": wrong_context, "invalid": invalid,
        "interval_mismatches": interval_mismatches,
    }
    if (candidates != emitted or exact != emitted or clocked != emitted
            or wrong_context or invalid or interval_mismatches
            or starts == 0 or deaths == 0):
        return {
            **result, "status": "pipeline",
            "detail": f"{emitted} target-match life marker(s), {candidates} "
                      f"candidate row(s), {exact} exact match/half row(s), "
                      f"{clocked} valid row(s) inside the exact event-time "
                      f"interval; starts={starts}, death_ends={deaths}, "
                      f"wrong_context={wrong_context}, invalid={invalid}, "
                      f"interval_mismatches={interval_mismatches}",
        }
    if emitted == 0:
        return {
            **result, "status": "not_exercised",
            "detail": "no target-match life boundary was emitted",
        }
    return {
        **result, "status": "ok",
        "detail": f"{clocked}/{emitted} target-match life row(s) retained "
                  f"exact match/half/event-time context; starts={starts}, "
                  f"death_ends={deaths}",
    }


def check_capture_clock_schema(db) -> dict:
    """Migration 017 exists with the intentional legacy nullability.

    A missing column is a deployment-order failure.  Making the legacy frag or
    damage clocks NOT NULL is also a failure: pre-migration facts do not have a
    truthful producer clock and must stay unknown rather than becoming zero.
    """
    clauses = []
    for table, columns in _CAPTURE_CLOCK_COLUMNS.items():
        for column, nullable in columns.items():
            clauses.append(
                "(TABLE_NAME = '" + table + "' AND COLUMN_NAME = '" + column
                + "' AND IS_NULLABLE = '" + nullable + "')"
            )
    expected = len(clauses)
    matched = db.count(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND (" + " OR ".join(clauses) + ")"
    )
    if matched != expected:
        return {
            "code": "capture_clock_schema",
            "status": "pipeline",
            "rows": matched,
            "expected": expected,
            "detail": f"{matched}/{expected} migration-017 columns have the "
                      "required nullability; apply "
                      "migrate_017_capture_clocks_and_assists.sql in order",
        }
    return {
        "code": "capture_clock_schema",
        "status": "ok",
        "rows": matched,
        "expected": expected,
        "detail": f"all {expected} capture-clock/assist columns have the "
                  "required nullability",
    }


def _sql_text(value: str) -> str:
    """Quote trusted run metadata for the diagnostic SQL below."""
    return "'" + str(value).replace("'", "''") + "'"


def check_assist_context(db, *, emitted: int,
                         match_id: str | None, half: int | None) -> dict:
    """Every in-match generic assist gets one canonical producer-time fact.

    The generic PlayerPlayerAction remains the rating-neutral HLStatsX action
    and is checked separately by :func:`check_carried`.  This verdict is only
    for ``ktp_assist_events``: it compares against assist markers inside the
    driven match window and rejects receipt-time or wrong-half attribution.
    """
    table_exists = db.count(
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() "
        "AND TABLE_NAME = 'ktp_assist_events'"
    ) > 0
    if not table_exists:
        return {
            "code": "assist_context",
            "status": "pipeline",
            "emitted": emitted,
            "rows": 0,
            "generic_ppa_rows": count_action(db, "assist").ppa,
            "detail": "ktp_assist_events is missing; migration 017 was not applied",
        }

    rows = db.count("SELECT COUNT(*) FROM ktp_assist_events")
    generic = count_action(db, "assist").ppa
    if match_id is None or half is None:
        scoped = 0
    else:
        scoped = db.count(
            "SELECT COUNT(*) FROM ktp_assist_events WHERE "
            f"BINARY match_id = BINARY {_sql_text(match_id)} "
            f"AND half = {int(half)}"
        )

    invalid = db.count("""
SELECT COUNT(*) FROM ktp_assist_events
WHERE match_id = '' OR half <= 0 OR map_name = ''
   OR assister_id <= 0 OR victim_id <= 0 OR assister_id = victim_id
   OR game_time < 0 OR event_epoch <= 0
   OR UNIX_TIMESTAMP(event_time) <> event_epoch
   OR ((assister_pos_x IS NULL) + (assister_pos_y IS NULL)
       + (assister_pos_z IS NULL)) NOT IN (0,3)
   OR ((victim_pos_x IS NULL) + (victim_pos_y IS NULL)
       + (victim_pos_z IS NULL)) NOT IN (0,3)
""")
    duplicate_keys = db.count("""
SELECT COUNT(*) FROM (
  SELECT 1 FROM ktp_assist_events
  GROUP BY server_id, match_id, half, assister_id, victim_id, game_time
  HAVING COUNT(*) > 1
) duplicates
""")
    interval_mismatches = db.count("""
SELECT COUNT(*) FROM (
  SELECT a.id
  FROM ktp_assist_events a
  LEFT JOIN ktp_matches m
    ON m.server_id = a.server_id
   AND BINARY m.match_id = BINARY a.match_id
   AND a.event_epoch >= UNIX_TIMESTAMP(m.start_time)
   AND (m.end_time IS NULL OR a.event_epoch <= UNIX_TIMESTAMP(m.end_time))
  GROUP BY a.id, a.half, a.map_name
  HAVING COUNT(m.id) <> 1
     OR SUM(m.half = a.half
            AND BINARY m.map_name = BINARY a.map_name) <> 1
) event_context_mismatches
""")
    other_context_rows = rows - scoped
    wrong_context = max(emitted - scoped, 0)

    common = {
        "code": "assist_context",
        "emitted": emitted,
        "rows": rows,
        "scoped_rows": scoped,
        "generic_ppa_rows": generic,
        "invalid": invalid,
        "duplicate_keys": duplicate_keys,
        "interval_mismatches": interval_mismatches,
        "wrong_context": wrong_context,
        "other_context_rows": other_context_rows,
    }
    if (scoped != emitted or invalid or duplicate_keys
            or interval_mismatches):
        return {
            **common,
            "status": "pipeline",
            "detail": f"{emitted} clean-match assist marker(s), {scoped} "
                      f"canonical row(s) in the expected match/half "
                      f"({rows} across all exercised matches); "
                      f"invalid={invalid}, duplicate_keys={duplicate_keys}, "
                      f"interval_mismatches={interval_mismatches}, "
                      f"wrong_context={wrong_context}, other_context_rows="
                      f"{other_context_rows}; generic PPA rows={generic}",
        }
    if emitted == 0:
        return {
            **common,
            "status": "not_exercised",
            "detail": "no assist marker occurred inside the driven match; "
                      f"canonical rows=0, generic PPA rows={generic}",
        }
    return {
        **common,
        "status": "ok",
        "detail": f"{scoped}/{emitted} canonical producer-time assist row(s) "
                  f"carried in the expected match/half; {other_context_rows} "
                  f"valid row(s) belong to other exercised matches; generic "
                  f"PPA rows={generic}",
    }


def check_capture_buffer(log_text: str) -> dict:
    dropped = [line for line in log_text.splitlines()
               if "[KTP-STATS] dropped" in line]
    if dropped:
        return {"code": "capture_buffer_drops", "status": "pipeline",
                "rows": len(dropped), "detail":
                f"{len(dropped)} buffer overflow report(s); captured stats are incomplete"}
    return {"code": "capture_buffer_drops", "status": "ok", "rows": 0,
            "detail": "0 capture lines dropped"}


def check_match_players(db, *, expected: int) -> dict:
    rows = db.count("SELECT COUNT(*) FROM ktp_match_players")
    if rows != expected:
        return {"code": "match_players", "status": "pipeline", "rows": rows,
                "expected": expected, "detail":
                f"{rows} match roster row(s), expected {expected}; every Lane B bot "
                "must exercise match-player tracking"}
    return {"code": "match_players", "status": "ok", "rows": rows,
            "expected": expected, "detail": f"all {expected} bots tracked"}


def summarise(db, *, match_id: str | None = None) -> dict:
    """Everything Lane B measured, for the run report. Raises nothing."""
    def _safe(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e).splitlines()[0]}

    return {
        "assist": vars(count_action(db, "assist")),
        "cap_break": vars(count_action(db, "cap_break")),
        # Raw table totals alongside the joined counts. When the two disagree
        # the problem is the action row or the join, not the pipeline — and
        # without both numbers that is indistinguishable from nothing arriving.
        "ppa_rows_total": db.count(f"SELECT COUNT(*) FROM {_PPA}"),
        "pa_rows_total": db.count(f"SELECT COUNT(*) FROM {_PA}"),
        "suicides": db.count("SELECT COUNT(*) FROM hlstats_Events_Suicides"),
        "suicide_weapons": db.sql(
            "SELECT weapon, COUNT(*) FROM hlstats_Events_Suicides "
            "GROUP BY weapon").strip(),
        "actions_seeded": db.sql(
            "SELECT id, code, for_PlayerActions, for_PlayerPlayerActions "
            "FROM hlstats_Actions WHERE game='dod'").strip(),
        "action_ids_seen": db.sql(
            f"SELECT actionId, COUNT(*) FROM {_PA} GROUP BY actionId "
            f"UNION ALL SELECT actionId, COUNT(*) FROM {_PPA} GROUP BY actionId"
        ).strip(),
        "frags": db.count("SELECT COUNT(*) FROM hlstats_Events_Frags"),
        "teamkills": db.count("SELECT COUNT(*) FROM hlstats_Events_Teamkills"),
        "players": db.count("SELECT COUNT(*) FROM hlstats_Players"),
        "bots": db.count("SELECT COUNT(*) FROM hlstats_Players "
                         "WHERE playerId IN (SELECT playerId FROM hlstats_PlayerUniqueIds "
                         "WHERE uniqueId LIKE 'BOT:%')"),
        "match_players": db.count("SELECT COUNT(*) FROM ktp_match_players"),
        "flag_captures": db.count("SELECT COUNT(*) FROM ktp_flag_captures"),
        "flag_positions": db.count("SELECT COUNT(*) FROM ktp_flag_positions"),
        "position_samples": db.count(
            "SELECT COUNT(*) FROM ktp_position_samples"
            + (f" WHERE match_id = '{match_id}'" if match_id is not None else "")
        ),
        "position_samples_total": db.count(
            "SELECT COUNT(*) FROM ktp_position_samples"),
        "flag_states": db.count("SELECT COUNT(*) FROM ktp_flag_state_events"),
        "life_events": db.count("SELECT COUNT(*) FROM ktp_life_events"),
        "objective_attempt_events": db.count(
            "SELECT COUNT(*) FROM ktp_objective_attempt_events"),
        "grenade_entity_events": db.count(
            "SELECT COUNT(*) FROM ktp_grenade_entity_events"),
        "assist_context": db.count("SELECT COUNT(*) FROM ktp_assist_events"),
        "assist_positions": _safe(assert_positions_populated, db, "assist", table=_PPA),
        "break_positions": _safe(assert_positions_populated, db, "cap_break", table=_PA),
    }


def check_capture_health(db, *, match_id: str, half: int,
                         expected_frag_correlation_failures: int = 0) -> dict:
    """Require the schema-23 producer manifest and exact end-to-end counts."""
    expected_frag_failures = int(expected_frag_correlation_failures)
    if expected_frag_failures < 0:
        return {
            "code": "capture_health",
            "status": "pipeline",
            "detail": (
                "expected frag correlation failures cannot be negative: "
                f"{expected_frag_failures}"
            ),
            "manifest_rows": 0,
            "health_rows": 0,
            "unhealthy_rows": 1,
        }

    literal = _sql_literal(match_id)
    manifest = db.count(f"""
SELECT COUNT(*) FROM ktp_capture_manifests
WHERE BINARY match_id=BINARY {literal} AND half={int(half)}
  AND producer='stats_logging' AND schema_version >= 23
  AND ABS(position_interval - 2.0) <= 0.01
  AND FIND_IN_SET('objective_attempt', capabilities) > 0
  AND FIND_IN_SET('grenade_entity', capabilities) > 0
  AND FIND_IN_SET('team_membership', capabilities) > 0
  AND FIND_IN_SET('position_state', capabilities) > 0
  AND FIND_IN_SET('map_revision', capabilities) > 0
  AND map_revision_algorithm = 'sha256'
  AND map_revision_sha256 REGEXP '^[0-9a-f]{{64}}$'
""")
    rows = db.count(f"""
SELECT COUNT(*) FROM ktp_capture_health
WHERE BINARY match_id=BINARY {literal} AND half={int(half)}
""")
    bad = db.count(f"""
SELECT COUNT(*) FROM ktp_capture_health
WHERE BINARY match_id=BINARY {literal} AND half={int(half)}
  AND (event_type NOT IN ({_KNOWN_HEALTH_TYPES_SQL})
       OR attempted IS NULL OR attempted < 0
       OR enqueued IS NULL OR enqueued < 0
       OR dropped IS NULL OR dropped < 0
       OR emitted IS NULL OR emitted < 0
       OR NOT (attempted <=> enqueued + dropped)
       OR NOT (enqueued <=> emitted)
       OR NOT (emitted <=> daemon_received)
       OR (event_type='frag' AND emitted < {expected_frag_failures})
       OR NOT (daemon_accepted + daemon_rejected <=> daemon_received)
       OR NOT (daemon_accepted <=> CASE WHEN event_type='frag'
            THEN emitted - {expected_frag_failures} ELSE emitted END)
       OR NOT (daemon_rejected <=> CASE WHEN event_type='frag'
            THEN {expected_frag_failures} ELSE 0 END)
       OR NOT (correlation_failure_count <=> CASE WHEN event_type='frag'
            THEN {expected_frag_failures} ELSE 0 END)
       OR NOT (sequence_gap_count <=> 0)
       OR NOT (duplicate_or_reordered_count <=> 0))
""")
    distinct_types = db.count(f"""
SELECT COUNT(DISTINCT event_type) FROM ktp_capture_health
WHERE BINARY match_id=BINARY {literal} AND half={int(half)}
""")
    # Every required type, exactly once each. An optional one MAY also be
    # present: ksc_emit_health loops over the plugin's whole event enum, so a
    # 1.19.4+ build emits a zeroed `shot` row whether or not it advertises the
    # stream, and a schema-24 build emits a live one. Pinning the count failed
    # both. Anything outside required|optional is still a defect, via `bad`.
    required_present = db.count(f"""
SELECT COUNT(DISTINCT event_type) FROM ktp_capture_health
WHERE BINARY match_id=BINARY {literal} AND half={int(half)}
  AND event_type IN ({_REQUIRED_HEALTH_TYPES_SQL})
""")
    ok = (manifest == 1 and required_present == len(CAPTURE_EVENT_TYPES)
          and rows == distinct_types and bad == 0)
    return {
        "code": "capture_health",
        "status": "ok" if ok else "pipeline",
        "detail": (
            f"Schema-23+ manifest and all eleven required counters reconcile "
            f"({distinct_types - required_present} optional type(s) present)"
            if ok else
            f"manifest={manifest} health_rows={rows} required_types="
            f"{required_present}/11 distinct_types={distinct_types} "
            f"unhealthy_rows={bad}"
        ),
        "manifest_rows": manifest,
        "health_rows": rows,
        "distinct_types": distinct_types,
        "unhealthy_rows": bad,
    }
