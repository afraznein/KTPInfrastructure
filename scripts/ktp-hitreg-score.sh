#!/bin/bash
# Scores finished (match, half) rows into ktp_hitreg_quality (KTPHLStatsX 036).
#
# Split out of ktp-data-server-health.sh, which only READS the table now: the
# INSERT ... SELECT is the heaviest statement that script ran, and a slow one
# held back every alert queued behind it.
#
# Exit: 0 scored (or nothing to score), 2 the query failed, timed out, or the
# previous run's statement is still running on the server.
# Run by ktp-hitreg-score.timer; a non-zero exit fires the OnFailure alert.

set -Eeuo pipefail

HITREG_SCORE_LIMIT="${HITREG_SCORE_LIMIT:-25}"
HITREG_SCORE_TIMEOUT="${HITREG_SCORE_TIMEOUT:-300}"
MYSQL_BIN="${MYSQL_BIN:-mysql}"

if ! [[ $HITREG_SCORE_LIMIT =~ ^[1-9][0-9]*$ ]]; then
    echo "HITREG_SCORE_LIMIT must be a positive integer, got '$HITREG_SCORE_LIMIT'" >&2
    exit 2
fi

# Capped per run so the first pass over a backlog is bounded; idx_damage_pair
# makes each lookup a seek.
# Killing the client does not stop the statement on the server, so the session
# lock is what keeps a second run from stacking on one that is still going.
if ! out=$(timeout --kill-after=10 "$HITREG_SCORE_TIMEOUT" "$MYSQL_BIN" hlstatsx -N -B -e "
        SELECT GET_LOCK('ktp_hitreg_score', 0) INTO @ktp_hitreg_lock;
        INSERT INTO ktp_hitreg_quality
            (match_id, half, server_id, match_end, clean_hits, registered_300ms,
             registered_1s, dead_target_hits, teammate_hits)
        SELECT c.match_id, c.half, c.server_id, c.match_end,
               SUM(s.tgt_dead = 0 AND s.tgt_team <> s.shooter_team
                   AND (COALESCE(s.trace_flags, 0) & 15) = 0 AND s.tgt_player_id IS NOT NULL),
               SUM(s.tgt_dead = 0 AND s.tgt_team <> s.shooter_team
                   AND (COALESCE(s.trace_flags, 0) & 15) = 0 AND s.tgt_player_id IS NOT NULL
                   AND EXISTS (SELECT 1 FROM ktp_damage_events d
                               WHERE d.match_id = s.match_id AND d.attacker_id = s.player_id
                                 AND d.victim_id = s.tgt_player_id
                                 AND d.game_time BETWEEN s.game_time - 0.30 AND s.game_time + 0.30)),
               SUM(s.tgt_dead = 0 AND s.tgt_team <> s.shooter_team
                   AND (COALESCE(s.trace_flags, 0) & 15) = 0 AND s.tgt_player_id IS NOT NULL
                   AND EXISTS (SELECT 1 FROM ktp_damage_events d
                               WHERE d.match_id = s.match_id AND d.attacker_id = s.player_id
                                 AND d.victim_id = s.tgt_player_id
                                 AND d.game_time BETWEEN s.game_time - 1.0 AND s.game_time + 1.0)),
               SUM(s.tgt_dead <> 0),
               SUM(s.tgt_dead = 0 AND s.tgt_team = s.shooter_team)
        FROM (SELECT m.match_id, m.half, m.server_id, m.end_time AS match_end
              FROM ktp_matches m
              WHERE @ktp_hitreg_lock = 1
                AND m.end_time IS NOT NULL
                AND m.end_time >= NOW() - INTERVAL 14 DAY
                AND m.end_time <= NOW() - INTERVAL 10 MINUTE
                AND NOT EXISTS (SELECT 1 FROM ktp_hitreg_quality q
                                WHERE q.match_id = m.match_id AND q.half = m.half)
                AND EXISTS (SELECT 1 FROM ktp_shot_events s0
                            WHERE s0.match_id = m.match_id AND s0.half = m.half
                              AND s0.tgt_dead IS NOT NULL)
              ORDER BY m.end_time LIMIT ${HITREG_SCORE_LIMIT}) c
        JOIN ktp_shot_events s ON s.match_id = c.match_id AND s.half = c.half
        WHERE s.tgt_dead IS NOT NULL
        GROUP BY c.match_id, c.half, c.server_id, c.match_end
        ON DUPLICATE KEY UPDATE id = id;
        SELECT ROW_COUNT(), COALESCE(@ktp_hitreg_lock, 0);" 2>&1); then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] hitreg scoring failed or timed out after ${HITREG_SCORE_TIMEOUT}s: $(printf '%s' "$out" | tail -c 300)" >&2
    exit 2
fi
last=$(printf '%s' "$out" | tail -1)
scored=${last%%$'\t'*}
locked=${last##*$'\t'}
if [ "$locked" != "1" ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] hitreg scoring skipped: an earlier run's statement still holds the lock on the server" >&2
    exit 2
fi
echo "[$(date '+%Y-%m-%d %H:%M:%S')] hitreg scoring: ${scored} half(s) scored (limit ${HITREG_SCORE_LIMIT})"
