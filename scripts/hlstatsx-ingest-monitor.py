#!/usr/bin/env python3
"""Watch the HLStatsX ingest path for the failures that are otherwise silent.

Written after the Philadelphia 2026 LAN, where three separate defects each cost
real data and none of them raised anything at the time:

  * 982 kill events never reached the daemon. GoldSrc `logaddress` is
    fire-and-forget UDP with no retry, so there is nothing to detect per-event --
    but the kernel counts the drops, and that counter was never read.
  * Every objective capture of the weekend was parsed and discarded because
    `hlstats_Actions` was unseeded. The daemon now warns; this reads that warning.
  * The Grand Final's second half produced events but no summary rows, because a
    plugin bug emitted an empty match id. Nothing compared the two.

Each check below is one of those, turned into something that fires on the day.
Exits non-zero when anything is found, so a systemd OnFailure can carry it to
Discord through the existing ktp-systemd-alert wiring.

Runs on the data server as root; MySQL is reached over the local socket so this
file carries no credentials (the repository is public).

    hlstatsx-ingest-monitor.py [--db hlstatsx] [--since 90]
                               [--logs /path/to/dod/logs] [--quiet]
                               [--gap-warn-max 2]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

STATE = "/var/lib/ktp/hlstatsx-ingest-monitor.json"

# hlstats.pl logs this once per code, the first time it is hit.
UNRESOLVED_CODE = re.compile(r"Unresolved action '([^']+)'")
SNMP = "/proc/net/snmp"
# The schema is two families with different collations: the upstream
# hlstats_Events_* tables are utf8mb4_unicode_ci, the KTP ktp_* tables are
# utf8mb4_0900_ai_ci. Joining match_id across them raises "Illegal mix of
# collations" and the query returns nothing at all -- which reads exactly like
# a clean result. Every join below pins the collation explicitly.
COLL = "COLLATE utf8mb4_unicode_ci"
# A half that records under this share of its own first half is not a quiet half,
# it is a lossy one. Real halves at the LAN sat at 0.83 and above; the defective
# ones came in at 0.44, 0.59 and 0.63.
HALF_RATIO_FLOOR = 0.70
# ...but only for halves that actually ran. A half far shorter than a real one is
# an abandoned or restarted match, not a lossy ingest, and comparing it on kills
# pages every time. Measured on the 2026-08-28 false alarm: h1 ran 1214s for 311
# kills, h2 ran 71s for 9, and a fresh match started 76s later. The two healthy
# matches in the same window both ran h2 for ~1214s and did not fire.
#
# A rate comparison alone does NOT rescue that case -- 0.256 k/s against 0.127
# k/s is half, not proportionate, because the opening seconds of any half are
# spawn and approach with nobody dying yet. Short halves are cheap to exclude and
# expensive to model, so exclude them: the floor is the mechanism, the rate is
# the refinement for everything above it.
HALF_MIN_SECONDS = 300
# Re-measured on the fleet over a 7-day window, above the floor: the LOWEST rate
# ratio among healthy matches was 0.82, so 0.70 has real headroom and the
# defective ones stay well under it. A 914s match sits in that set at 0.95 --
# shorter than a standard half and correctly kept, which is what the duration
# floor has to allow.
# Kills reach ktp_match_stats only at match end, all halves at once (mid-match
# writes carry score alone), so a live match's summary is short by design. Both
# checks below are scoped to finished matches; keyed on the half they fire on every live one.
SETTLE_MINUTES = 10
# A match sitting at HALFTIME has exactly one row, h1, and it has an end_time --
# so COUNT(*) = COUNT(end_time) is satisfied and the match reads as finished
# while it is still being played. Its absent h2 summary then looks like an ingest
# gap. Requiring an h2 row outright would hide a genuinely abandoned first half,
# so single-half matches get a longer settle instead: long enough that a real
# halftime would have started h2, short enough to still report the abandoned one.
SINGLE_HALF_SETTLE_MINUTES = 45
# Nine halves between 2026-08-26 and 2026-10-24 received every marker the producer
# sent and stored none of them. ktp-data-server-health.sh ALREADY pages on that --
# `capture-half-loss` scored the 10-24 half at "100% of 5729 position events lost"
# and took fourteen keys down at 19:17:09, the same hour the half ended. What no
# surface carried was the CAUSE, nine times running, and the cause is one line of
# arithmetic away: compare the half's own marker stamp against the ktp_matches
# interval the daemon resolves it against. This check exists for that sentence.
#
# It is deliberately keyed on the half rather than the stream: the health script's
# leg reports the worst (half, event_type) ratio, so one dead half arrives as
# fourteen separate keys and the half-wide shape has to be reassembled by hand.
#
# Threshold measured over the whole ktp_capture_health history (1,713 half-groups,
# 2026-08-31 to 2026-11-04): 1,704 groups lose no stream outright, exactly ONE
# loses a single stream, and the remaining eight lose 4, 5, 5, 10, 11, 12, 12 and
# 13. The gap between 1 and 4 is the signal. The lone 1-stream group is a
# one-second boundary race -- a team_membership marker stamped 22:38:05 against an
# interval closed at 22:38:04, one event -- and paging on that trains the reader to
# ignore the finding that matters. Two is the floor with a 2x margin either side.
CAPTURE_LOSS_MIN_STREAMS = 2
# A half whose start the daemon stamped late rejects its own go-live snapshot --
# 12 life + 12 position + 5 flag rows on a 12-player, 5-flag map -- as "found 0
# event-time match intervals", and only that. More rows or more streams than one
# snapshot is a backlog large enough to have cost more than the snapshot: on
# 2026-11-10 the 25 s one cost 282 rows over 12 streams and dropped frags beside it.
# Interim until the producer's KTP_MATCH_START carries its own event_epoch.
FOUND0_REASON = "found 0 event-time match intervals"
FOUND0_MAX_ROWS = 50
FOUND0_MAX_STREAMS = 3
# frag and damage are the streams a lost UDP line cannot be re-derived for;
# sequence_gap_count is the gaps still open when the health row was written.
# The kill stream's health rows are `frag`; `frag_context` is the marker's log
# verb, not a health stream, and watching it checks nothing.
GAP_STREAMS = ("frag", "damage")
# The health stream whose `emitted` is the producer's count of kills in the half.
# It equals the game log's non-teamkill kill lines, so emitted minus the half's
# hlstats_Events_Frags rows is kills the daemon never stored.
KILL_STREAM = "frag"
# A stray event or two per half is ordinary UDP intake loss; a backlog loses dozens.
# The kill-loss leg shares this ceiling: same transport, same per-half tolerance.
GAP_WARN_MAX = 2
# A watched stream with no health rows at all over this long, while other streams
# have them, is a wrong name or a producer that stopped emitting it. Either way
# every check keyed on it passes vacuously. A week spans every match night.
STREAM_PRESENCE_DAYS = 7
# Finished: KTP_MATCH_END arrived, every half has an end_time, and the last settled
# (longer if only one half exists). end_time alone is not an end: KTP_HALF_END and the
# daemon's idle expiry ('expired') set it too, and a lost end is the daemon's own alarm.
FINISHED = """
  m.match_id IN (
    SELECT match_id FROM ktp_matches GROUP BY match_id
    HAVING COUNT(*) = COUNT(end_time)
       AND COUNT(end_status) > 0
       AND COALESCE(SUM(end_status = 'expired'), 0) = 0
       AND MAX(end_time) < NOW() - INTERVAL {settle} MINUTE
       AND (MAX(half) >= 2
            OR MAX(end_time) < NOW() - INTERVAL {single} MINUTE)
  )
"""


def q(db: str, sql: str) -> list[list[str]]:
    out = subprocess.run(
        ["mysql", "--default-character-set=utf8mb4", "--batch", "--raw", "-N", db, "-e", sql],
        capture_output=True, text=True, errors="replace")
    if out.returncode:
        raise SystemExit("mysql failed: %s" % out.stderr.strip()[:400])
    return [ln.split("\t") for ln in out.stdout.splitlines() if ln]


def udp_counters() -> dict[str, int]:
    """RcvbufErrors is the only evidence that log lines were dropped in transit."""
    try:
        with open(SNMP) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return {}
    for i, ln in enumerate(lines):
        if ln.startswith("Udp:") and not ln.startswith("UdpLite:") and "InDatagrams" in ln:
            keys = ln.split()[1:]
            vals = lines[i + 1].split()[1:]
            return {k: int(v) for k, v in zip(keys, vals)}
    return {}


def load_state() -> dict:
    try:
        with open(STATE) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh, indent=1)
    os.replace(tmp, STATE)          # never leave a half-written state file behind


def check_udp_drops(findings: list[str], info: list[str]) -> None:
    now = udp_counters()
    if not now:
        return
    state = load_state()
    prev = state.get("udp", {})
    save_state({**state, "udp": now, "udp_at": int(time.time())})

    total = now.get("RcvbufErrors", 0)
    info.append("udp RcvbufErrors total=%d InErrors=%d" % (total, now.get("InErrors", 0)))
    if not prev:
        info.append("udp: first run, no delta yet")
        return
    delta = total - prev.get("RcvbufErrors", 0)
    if delta > 0:
        findings.append(
            "UDP receive buffer overflowed %d times since the last check -- log lines "
            "were dropped before the daemon saw them. Raise net.core.rmem_max, or move "
            "the daemon off a box that is also running game servers." % delta)


def check_missing_halves(db: str, since: int, findings: list[str]) -> None:
    """A half that played but produced no summary rows -- the empty-matchid shape."""
    rows = q(db, """
        SELECT m.match_id, m.half, m.start_time
        FROM ktp_matches m
        LEFT JOIN (SELECT DISTINCT match_id, half FROM ktp_match_stats) s
          ON s.match_id {c} = m.match_id {c} AND s.half = m.half
        WHERE m.end_time IS NOT NULL
          AND m.start_time > NOW() - INTERVAL {since} MINUTE
          AND s.match_id IS NULL
          AND TIMESTAMPDIFF(SECOND, m.start_time, m.end_time) > 60
          AND {finished}
        ORDER BY m.start_time
    """.format(c=COLL, since=int(since), finished=FINISHED.format(settle=SETTLE_MINUTES, single=SINGLE_HALF_SETTLE_MINUTES)))
    for mid, half, started in rows:
        findings.append("half with no stats rows at all: %s h%s (started %s)" % (mid, half, started))


def check_aggregate_vs_events(db: str, since: int, findings: list[str],
                              info_only: list[str]) -> None:
    """The summary and the events it summarises should agree. When they do not,
    one of the two pipelines stopped and only this comparison can tell.

    Selects halves that ENDED in the window and counts each one whole. Windowing
    the frag rows by eventTime instead clips any half that started before the
    window, and the clipped count then reads as a summary running ahead.
    """
    rows = q(db, """
        SELECT m.match_id, m.half,
               (SELECT COUNT(*) FROM hlstats_Events_Frags f
                 WHERE f.match_id = m.match_id {c} AND f.half = m.half) frags,
               (SELECT IFNULL(SUM(s.kills), 0) FROM ktp_match_stats s
                 WHERE s.match_id = m.match_id AND s.half = m.half) kills
        FROM (SELECT match_id, half FROM ktp_matches
              WHERE half > 0 AND end_time IS NOT NULL
                AND end_time > NOW() - INTERVAL {since} MINUTE
              GROUP BY match_id, half) m
        WHERE {finished}
        HAVING frags <> kills
    """.format(c=COLL, since=int(since),
               finished=FINISHED.format(settle=SETTLE_MINUTES, single=SINGLE_HALF_SETTLE_MINUTES)))
    for mid, half, frags, kills in rows:
        frags, kills = int(frags), int(kills)
        if frags > kills:
            findings.append("summary is SHORT of its events: %s h%s -- %d frags but only "
                            "%d kills recorded" % (mid, half, frags, kills))
        elif frags < kills:
            # recordEvent only stamps match_id while the round is live, so a kill
            # outside a live round lands untagged and the summary can run ahead.
            info_only.append("summary ahead of tagged events (kills outside a live "
                             "round are untagged): %s h%s -- %d frags, %d kills"
                             % (mid, half, frags, kills))


def check_half_ratio(db: str, since: int, findings: list[str]) -> None:
    """Second halves that came in far under their own first half. Catches partial
    ingest loss, which leaves plausible-looking rows rather than an obvious gap."""
    rows = q(db, """
        SELECT h1.match_id, h1.k, h2.k, d1.secs, d2.secs
        FROM (SELECT match_id, SUM(kills) k FROM ktp_match_stats WHERE half = 1 GROUP BY match_id) h1
        JOIN (SELECT match_id, SUM(kills) k FROM ktp_match_stats WHERE half = 2 GROUP BY match_id) h2
          ON h2.match_id COLLATE utf8mb4_unicode_ci = h1.match_id COLLATE utf8mb4_unicode_ci
        JOIN (SELECT match_id, MAX(TIMESTAMPDIFF(SECOND, start_time, end_time)) secs
                FROM ktp_matches WHERE half = 1 AND end_time IS NOT NULL GROUP BY match_id) d1
          ON d1.match_id COLLATE utf8mb4_unicode_ci = h1.match_id COLLATE utf8mb4_unicode_ci
        JOIN (SELECT match_id, MAX(TIMESTAMPDIFF(SECOND, start_time, end_time)) secs
                FROM ktp_matches WHERE half = 2 AND end_time IS NOT NULL GROUP BY match_id) d2
          ON d2.match_id COLLATE utf8mb4_unicode_ci = h1.match_id COLLATE utf8mb4_unicode_ci
        JOIN (SELECT match_id, MAX(start_time) st FROM ktp_matches GROUP BY match_id) m
          ON m.match_id COLLATE utf8mb4_unicode_ci = h1.match_id COLLATE utf8mb4_unicode_ci
        WHERE m.st > NOW() - INTERVAL %d MINUTE
          AND h1.k > 60
          AND d1.secs >= %d
          AND d2.secs >= %d
          AND (h2.k / d2.secs) < (h1.k / d1.secs) * %s
    """ % (since, HALF_MIN_SECONDS, HALF_MIN_SECONDS, HALF_RATIO_FLOOR))
    for mid, k1, k2, s1, s2 in rows:
        r1 = int(k1) / int(s1)
        r2 = int(k2) / int(s2)
        findings.append(
            "half 2 rate far under half 1: %s -- %s kills in %ss (%.3f/s) then "
            "%s kills in %ss (%.3f/s), %.0f%% of the rate"
            % (mid, k1, s1, r1, k2, s2, r2, 100.0 * r2 / r1))


def check_capture_total_loss(db: str, since: int, findings: list[str]) -> None:
    """Halves where the capture streams received everything and kept nothing.

    `daemon_rejected == daemon_received` with a non-zero receive means the daemon
    saw every marker the producer sent and wrote none of them. Both known causes
    are the same mechanism: `doEvent_KTPMatchStart` upserts `ktp_matches` on
    (match_id, half) and only ever fills a NULL match_type, so a (match_id, half)
    that comes round twice keeps the FIRST interval's start_time and end_time.
    `ktpResolveProducerEventContext` then finds no interval containing the half's
    own event epochs, and every event-time-gated stream drops with
    "found 0 event-time match intervals". Seen two ways on the fleet: a reused
    match_id (a captain typing ".confirm" at the 1.3 Queue ID prompt made
    `1.3-confirm-NY1`, an id an earlier match on that instance already owned eight
    months before -- refused since KTPMatchHandler 0.10.180, which is fielded) and a
    half replayed after its own interval was closed, which nothing refuses: the
    upsert cannot reopen a closed interval, so the second run of a (match_id, half)
    is still lost today. Nothing here tells the two apart -- both stamp after their
    own interval and take the same branch below -- so a hit is not evidence that
    the refused shape has returned.

    No settle window, unlike the summary checks: a health row records a rejection
    that has already happened, so a half still being written can only under-count.
    Both ktp_capture_health and ktp_matches are ktp_* tables, so this join needs no
    explicit collation -- COLL is for the upstream hlstats_Events_* family.
    """
    rows = q(db, """
        SELECT h.server_id, h.match_id, h.half,
               SUM(h.daemon_received > 0 AND h.daemon_rejected = h.daemon_received) lost,
               COUNT(*) streams,
               SUM(CASE WHEN h.daemon_received > 0
                         AND h.daemon_rejected = h.daemon_received
                        THEN h.daemon_rejected ELSE 0 END) events_lost,
               FROM_UNIXTIME(MIN(h.event_epoch)) marker_stamp,
               IFNULL(MAX(m.start_time), '') iv_start,
               IFNULL(MAX(m.end_time), '') iv_end,
               IFNULL(MAX(m.id IS NOT NULL), 0) iv_present
        FROM ktp_capture_health h
        LEFT JOIN ktp_matches m
               ON m.match_id = h.match_id AND m.half = h.half
              AND m.server_id = h.server_id
        WHERE h.event_time > NOW() - INTERVAL %d MINUTE
        GROUP BY h.server_id, h.match_id, h.half
        HAVING lost >= %d
        ORDER BY marker_stamp
    """ % (int(since), CAPTURE_LOSS_MIN_STREAMS))
    for sid, mid, half, lost, streams, events, stamp, iv_start, iv_end, iv_present in rows:
        # The HAVING above is for the server's benefit; this is the floor itself,
        # off the same constant, so the threshold is exercised rather than asserted
        # as a string in a test that cannot run the query.
        if int(lost) < CAPTURE_LOSS_MIN_STREAMS:
            continue
        if not int(iv_present):
            why = ("There is no ktp_matches row for that (server, match, half) at "
                   "all, so no interval can contain the half.")
        elif stamp < iv_start:
            why = ("The half's own markers are stamped %s but its ktp_matches "
                   "interval starts %s -- the interval belongs to a later run of "
                   "the same (match_id, half)." % (stamp, iv_start))
        elif iv_end and stamp > iv_end:
            why = ("The half's own markers are stamped %s but its ktp_matches "
                   "interval is %s..%s -- the interval belongs to an earlier run "
                   "of the same (match_id, half), and the upsert on (match_id, "
                   "half) never refreshed it." % (stamp, iv_start, iv_end))
        else:
            why = ("The ktp_matches interval %s..%s does contain the markers "
                   "(stamped %s), so this is NOT the stale-interval shape -- read "
                   "rejection_reasons on these rows before assuming a cause."
                   % (iv_start, iv_end or "open", stamp))
        findings.append(
            "capture TOTAL LOSS: %s h%s on server %s -- %s of %s streams rejected "
            "every event they received, %s events discarded. %s Nothing downstream "
            "of ktp_capture_health can tell this half from one that was never "
            "played." % (mid, half, sid, lost, streams, events, why))


def found0_count(reasons: str) -> int:
    """Rows a rejection_reasons string attributes to FOUND0_REASON.

    The column is `reason=count;reason=count`, most frequent first, with `=` and
    `;` scrubbed out of each reason, so a reason never splits. It is truncated at
    255 characters, so this is a floor, never an overcount.
    """
    total = 0
    for part in (reasons or "").split(";"):
        reason, sep, count = part.rpartition("=")
        if sep and FOUND0_REASON in reason and count.isdigit():
            total += int(count)
    return total


def check_capture_partial_rejection(db: str, since: int, findings: list[str]) -> None:
    """Halves that rejected more than one go-live snapshot as outside their interval.

    The total-loss check needs whole streams lost; a half stamped late by an ingest
    backlog loses only its first rows on each stream and stays under it. Halves
    that ARE a total loss are left to that check, so one half is not reported twice.
    """
    rows = q(db, """
        SELECT server_id, match_id, half, event_type, rejection_reasons,
               (daemon_received > 0 AND daemon_rejected = daemon_received) lost
        FROM ktp_capture_health
        WHERE event_time > NOW() - INTERVAL %d MINUTE
          AND rejection_reasons LIKE '%%%s%%'
    """ % (int(since), FOUND0_REASON))
    halves: dict[tuple[str, str, str], dict] = {}
    for sid, mid, half, etype, reasons, lost in rows:
        n = found0_count(reasons)
        if n <= 0:
            continue
        h = halves.setdefault((sid, mid, half), {"rows": 0, "streams": set(), "lost": 0})
        h["rows"] += n
        h["streams"].add(etype)
        h["lost"] += int(lost)
    for (sid, mid, half), h in sorted(halves.items()):
        if h["lost"] >= CAPTURE_LOSS_MIN_STREAMS:
            continue
        if h["rows"] <= FOUND0_MAX_ROWS and len(h["streams"]) <= FOUND0_MAX_STREAMS:
            continue
        findings.append(
            "capture PARTIAL LOSS: %s h%s on server %s -- %d rows over %d streams (%s) "
            "rejected as \"%s\", more than one go-live snapshot (>%d rows or >%d "
            "streams). The usual cause is the daemon stamping the half's start late "
            "behind an ingest backlog; compare the game log's KTP_MATCH_START time "
            "with ktp_matches.start_time, and check frag/damage sequence gaps for "
            "the same half." % (mid, half, sid, h["rows"], len(h["streams"]),
                                 ",".join(sorted(h["streams"])), FOUND0_REASON,
                                 FOUND0_MAX_ROWS, FOUND0_MAX_STREAMS))


def check_capture_sequence_gaps(db: str, since: int, findings: list[str],
                                warnings: list[str], warn_max: int = GAP_WARN_MAX) -> None:
    """frag or damage events the producer emitted and the daemon never got.

    A gap of at most warn_max events on a (half, stream) is a warning; more pages.
    """
    rows = q(db, """
        SELECT server_id, match_id, half, event_type, sequence_gap_count,
               emitted, daemon_received
        FROM ktp_capture_health
        WHERE event_time > NOW() - INTERVAL %d MINUTE
          AND event_type IN (%s)
          AND sequence_gap_count > 0
        ORDER BY server_id, match_id, half, event_type
    """ % (int(since), ", ".join("'%s'" % t for t in GAP_STREAMS)))
    for sid, mid, half, etype, gaps, emitted, received in rows:
        if int(gaps) <= 0:
            continue
        if int(gaps) <= warn_max:
            warnings.append(
                "capture sequence gap (small, not paged): %s h%s on server %s -- %s has "
                "%s open gap(s), %s emitted / %s received" % (mid, half, sid, etype, gaps,
                                                             emitted, received))
            continue
        findings.append(
            "capture SEQUENCE GAP: %s h%s on server %s -- %s still has %s open "
            "gap(s), %s emitted / %s received. Those events never reached the "
            "daemon (UDP intake loss), and the backlog that drops them usually "
            "drops kill lines too -- check hlstats_Events_Frags for this half." % (mid, half, sid, etype, gaps, emitted, received))


def check_watched_streams_present(db: str, findings: list[str], info: list[str],
                                  days: int = STREAM_PRESENCE_DAYS) -> None:
    """Every stream a check is keyed on must exist, or that check passes on nothing."""
    rows = q(db, """
        SELECT event_type, COUNT(*) FROM ktp_capture_health
        WHERE event_time > NOW() - INTERVAL %d DAY
        GROUP BY event_type
    """ % int(days))
    seen = {etype: int(n) for etype, n in rows}
    total = sum(seen.values())
    if not total:
        # No capture at all is a quiet week or a dead producer, not a wrong name, and
        # the other checks have nothing to read either; say so rather than pass.
        info.append("capture health: no rows in %d days, watched stream names not "
                    "verified" % days)
        return
    for stream in sorted(set(GAP_STREAMS) | {KILL_STREAM}):
        if seen.get(stream, 0):
            continue
        findings.append(
            "monitor MISCONFIGURED: watched stream '%s' has 0 ktp_capture_health rows "
            "in %d days while %d other stream(s) wrote %d -- the name is wrong or the "
            "producer stopped emitting it, and every check keyed on it is passing on "
            "nothing. Streams present: %s." % (stream, days, len(seen), total,
                                               ", ".join(sorted(seen))))


def check_kill_loss(db: str, since: int, findings: list[str], warnings: list[str],
                    info: list[str], warn_max: int = GAP_WARN_MAX) -> None:
    """Kills the producer emitted that never became a frag row.

    A resent capture marker cannot restore the kill line itself, and a lost kill
    line need not leave a sequence gap open, so the gap leg misses these. Same
    ceiling as the gap leg: up to warn_max per half warns, more pages.

    A freeze-time kill is stored with match_id NULL on purpose but keeps its producer
    match and half, so it is found by those and counted as stored, never as lost.
    """
    # Two subqueries, not an OR: each uses its own index, and the OR form timed out.
    rows = q(db, """
        SELECT h.server_id, h.match_id, h.half, h.emitted,
               (SELECT COUNT(*) FROM hlstats_Events_Frags f
                 WHERE f.match_id = h.match_id {c} AND f.half = h.half) frags,
               (SELECT COUNT(*) FROM hlstats_Events_Frags u
                 WHERE u.producer_match_id = h.match_id {c} AND u.producer_half = h.half
                   AND u.match_id IS NULL) freeze
        FROM (SELECT server_id, match_id, half, SUM(emitted) emitted
              FROM ktp_capture_health
              WHERE event_type = '{stream}' AND match_id <> '' AND half > 0
                AND event_time > NOW() - INTERVAL {since} MINUTE
                AND event_time <= NOW() - INTERVAL {settle} MINUTE
              GROUP BY server_id, match_id, half) h
        ORDER BY h.server_id, h.match_id, h.half
    """.format(c=COLL, stream=KILL_STREAM, since=int(since), settle=SETTLE_MINUTES))
    for sid, mid, half, emitted, tagged, freeze in rows:
        emitted, freeze = int(emitted), int(freeze)
        frags = int(tagged) + freeze
        if freeze:
            info.append("%s h%s on server %s: %d freeze-time kill(s) stored untagged "
                        "(match_id NULL), counted as stored" % (mid, half, sid, freeze))
        lost = emitted - frags
        if lost < 0:
            info.append("more frag rows than kills emitted: %s h%s on server %s -- %d "
                        "emitted, %d frag rows" % (mid, half, sid, emitted, frags))
            continue
        if lost == 0:
            continue
        if lost <= warn_max:
            warnings.append(
                "kill loss (small, not paged): %s h%s on server %s -- %d kill(s) "
                "emitted, %d frag rows, %d lost" % (mid, half, sid, emitted, frags, lost))
            continue
        findings.append(
            "KILL LOSS: %s h%s on server %s -- the producer emitted %d kills and "
            "hlstats_Events_Frags holds %d for the half, so %d were never stored. "
            "Those kills and deaths are missing from career and skill data; the "
            "game log on the host still has the lines." % (mid, half, sid, emitted,
                                                          frags, lost))


def check_unresolved_actions(findings: list[str], info: list[str]) -> None:
    """Read the daemon's own health line. Silent unless it has something to say."""
    out = subprocess.run(
        ["journalctl", "-u", "hlstatsx", "--since", "-30min", "--no-pager", "-o", "cat"],
        capture_output=True, text=True, errors="replace")
    if out.returncode:
        return
    last = None
    for ln in out.stdout.splitlines():
        if "KTP_HEALTH" in ln:
            last = ln
    if not last:
        return
    info.append("daemon health: " + last.strip()[-120:])
    m = re.search(r"unresolved_actions=(\d+)", last)
    if m:
        total = int(m.group(1))
        state = load_state()
        prev = state.get("unresolved_actions")
        save_state({**state, "unresolved_actions": total,
                    "unresolved_actions_at": int(time.time())})
        info.append("daemon unresolved_actions lifetime=%d" % total)

        # A reload zeroes the set, so a count below the last one describes a different
        # daemon generation and every code in it is new to us. Treating that as 0 is what
        # keeps a restart onto a non-zero count from going silent.
        restarted = prev is not None and total < prev
        base = 0 if prev is None or restarted else prev
        if prev is None:
            info.append("unresolved_actions: first run, no delta yet")
        elif restarted:
            info.append("unresolved_actions: counter reset, daemon restarted")

        if total > base:
            # hlstats.pl logs a code's FIRST sighting only, so a name is in this window
            # exactly when the code is new -- the case that reports. An older code cannot
            # be named from here, and saying so beats implying the list is complete.
            named = sorted(set(UNRESOLVED_CODE.findall(out.stdout)))
            where = (" Named in this window: %s." % ", ".join(named) if named
                     else " No first-sighting line is in this window, so the code cannot"
                          " be named from it.")
            findings.append(
                "daemon hit %d new unresolved action(s) since the last check (lifetime "
                "%d).%s The event is discarded. Name the code before acting -- a code "
                "`dod.so` does not implement is a player's own bind and must NOT be "
                "seeded." % (total - base, total, where))
        elif total:
            info.append(
                "unresolved_actions: %d known, unchanged since the last check -- a "
                "process-lifetime set, zeroed only by a daemon reload" % total)

    m = re.search(r"sql_failed=(\d+)", last)
    if m:
        total = int(m.group(1))
        state = load_state()
        prev = state.get("sql_failed")
        save_state({**state, "sql_failed": total, "sql_failed_at": int(time.time())})
        info.append("daemon sql_failed lifetime=%d" % total)
        if prev is None:
            info.append("sql_failed: first run, no delta yet")
        elif total < prev:
            # Cumulative, and only ever zeroed at daemon startup.
            info.append("sql_failed: counter reset, daemon restarted")
        elif total > prev:
            findings.append(
                "daemon failed %d SQL write(s) since the last check (lifetime %d) -- "
                "writes are being lost after retry. journalctl -u hlstatsx | grep "
                "SQL_ERROR names the table." % (total - prev, total))


def check_logs_against_db(db: str, logdir: str, since: int, findings: list[str]) -> None:
    """LAN only: when the game servers share a box with the daemon, their own logs
    are the ground truth and the comparison that would have caught everything.
    Counts kill lines per half window and holds them against the frag rows."""
    if not os.path.isdir(logdir):
        findings.append("log directory not found: %s" % logdir)
        return
    halves = q(db, """
        SELECT match_id, half, start_time, end_time FROM ktp_matches
        WHERE end_time IS NOT NULL AND start_time > NOW() - INTERVAL %d MINUTE
    """ % since)
    if not halves:
        return
    kills: list[str] = []
    for name in sorted(os.listdir(logdir)):
        if not name.startswith("L") or not name.endswith(".log"):
            continue
        try:
            with open(os.path.join(logdir, name), errors="replace") as fh:
                kills.extend(ln for ln in fh if '" killed "' in ln)
        except OSError:
            continue
    stamp = re.compile(r"^L (\d{2})/(\d{2})/(\d{4}) - (\d{2}:\d{2}:\d{2}):")
    stamped = []
    for ln in kills:
        m = stamp.match(ln)
        if m:
            stamped.append("%s-%s-%s %s" % (m.group(3), m.group(1), m.group(2), m.group(4)))
    for mid, half, st, en in halves:
        n = sum(1 for t in stamped if st <= t <= en)
        if not n:
            continue
        got = q(db, "SELECT COUNT(*) FROM hlstats_Events_Frags "
                    "WHERE match_id='%s' AND half=%s" % (mid, half))
        have = int(got[0][0]) if got else 0
        if n - have > max(3, n * 0.02):
            findings.append("log vs database: %s h%s -- %d kills in the log, %d in the "
                            "database (%d missing)" % (mid, half, n, have, n - have))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="hlstatsx")
    ap.add_argument("--since", type=int, default=90, help="minutes to look back (default 90)")
    ap.add_argument("--logs", help="game log directory; enables log-vs-database checking "
                                   "(LAN deploys, where servers and daemon share a host)")
    ap.add_argument("--quiet", action="store_true", help="print only findings and warnings")
    ap.add_argument("--gap-warn-max", type=int, default=GAP_WARN_MAX,
                    help="largest per-half sequence gap or kill loss that warns "
                         "instead of paging (default %d)" % GAP_WARN_MAX)
    args = ap.parse_args()

    findings: list[str] = []
    info: list[str] = []
    warnings: list[str] = []

    check_udp_drops(findings, info)
    check_missing_halves(args.db, args.since, findings)
    check_aggregate_vs_events(args.db, args.since, findings, info)
    check_half_ratio(args.db, args.since, findings)
    check_capture_total_loss(args.db, args.since, findings)
    check_capture_partial_rejection(args.db, args.since, findings)
    check_capture_sequence_gaps(args.db, args.since, findings, warnings, args.gap_warn_max)
    check_kill_loss(args.db, args.since, findings, warnings, info, args.gap_warn_max)
    check_watched_streams_present(args.db, findings, info)
    check_unresolved_actions(findings, info)
    if args.logs:
        check_logs_against_db(args.db, args.logs, args.since, findings)

    if not args.quiet:
        for line in info:
            print("  %s" % line)
    # Printed even under --quiet: a warning is worth seeing, just not worth a page.
    for w in warnings:
        print("  ?? %s" % w)
    if findings:
        print("HLStatsX ingest: %d finding(s) in the last %d minutes" % (len(findings), args.since))
        for f in findings:
            print("  !! %s" % f)
        return 1
    if not args.quiet:
        print("HLStatsX ingest: clean over the last %d minutes%s"
              % (args.since, " (%d warning(s))" % len(warnings) if warnings else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
