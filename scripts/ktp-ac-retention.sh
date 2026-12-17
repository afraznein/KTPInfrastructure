#!/bin/bash
# KTP AntiCheat data retention (data server, root)
#
# The 2026-05-23 weapon-timeline migration promised a "ktp-ac-retention daily
# cron" that never existed (found in the 2026-07 hardening review, W1-7).
# This is the canonical implementation. The sweeps:
#
#   1. Evidence bundles: /opt/ktp-ac-api/uploads/YYYY-MM-DD/ day-dirs older
#      than UPLOAD_RETENTION_DAYS. DB session rows (verdicts, review state)
#      are kept forever — only the raw ZIPs age out, and each pruned bundle's
#      zip_path is nulled so /api/mybundles availability stays truthful.
#      Sessions still under admin review past the window should be exported
#      before they age out.
#   2. Weapon timeline rows (ktp_ac_weapon_hits / _switches) older than
#      WEAPON_RETENTION_DAYS, deleted in LIMIT-batches — a naive one-shot
#      DELETE of tens of millions of rows on spinning rust stalls the shared
#      MySQL (HLStatsX lives on the same instance).
#   3. Expired session tokens (24h TTL rows were never purged) older than
#      TOKEN_RETENTION_DAYS past expiry.
#   4. ktp_net_sessions identity: name + steam_id blanked on rows older than
#      NET_IDENTITY_RETENTION_DAYS. The only sweep that is an UPDATE rather
#      than a DELETE -- the operator ruled on 2026-10-08 that the per-connection
#      netcode metrics are kept indefinitely and only the identity ages out, so
#      deleting the row would take the measurement with the name. Same
#      blank-rather-than-delete shape as sweep 1's zip_path.
#   5. ktp_net_intervals identity: the per-interval worst-player name columns
#      set to NULL on rows older than the same NET_IDENTITY_RETENTION_DAYS. The
#      interval metrics and the *_slot columns stay; only the names age out.
#      Bounded below by NET_INTERVALS_FLOOR, written after each completed sweep:
#      no index covers the twelve name columns, so an unbounded sweep re-reads
#      every already-blanked row past the horizon, every night.
#   6. ktp_net_clients and ktp_client_settings identity: name + steam_id blanked
#      past the same horizon, sweep 4's shape exactly (KTPProfileAggregator
#      sql/2026-10-19-001). Each is guarded on the table existing -- the DDL is
#      operator-applied and this cron runs before it lands -- so an absent table
#      is logged and skipped, never a failed run.
#   7. Opt-in connection telemetry (ktp_ac_conn_telemetry_sessions / _samples,
#      KTPAntiCheat migration 136) DELETED past CONN_TELEMETRY_RETENTION_DAYS.
#      Aged by server_now_utc, the API's UTC clock when the bundle arrived
#      (migration 165): the client's started_at is untrusted, and ingested_at
#      restarts on every recompute. Rows from before 165 have no server_now_utc
#      and age by ingested_at instead. Samples go first, then their sessions,
#      against one cutoff read up front, so a crash or a slow night never
#      orphans samples the predicate can no longer reach. Skipped, not failed,
#      until migration 165 is applied.
#
# Uses the root MySQL socket (same auth as migrations: `mysql hlstatsx`).
# Cron: /etc/cron.d/ktp-ac-retention (04:40 ET daily, after ktp-backup).
# DRY_RUN=1 prints what would be deleted or blanked without touching anything.

set -euo pipefail

UPLOADS_DIR="${UPLOADS_DIR:-/opt/ktp-ac-api/uploads}"
# Opt-in by design: unset means DO NOT SWEEP. A default that deletes evidence is the
# wrong failure mode for an append-only archive -- an operator who forgets to set it
# loses bundles, which is what happened before the 2026-08-16 hold. 0 = retain all.
UPLOAD_RETENTION_DAYS="${UPLOAD_RETENTION_DAYS:-0}"
# Weapon rows are what explain a retained bundle, and bundles are held indefinitely,
# so the default is the ruled 36500. A hand run or a cron file restored
# without its override must not fall back to a shorter horizon.
WEAPON_RETENTION_DAYS="${WEAPON_RETENTION_DAYS:-36500}"
# Never shorter than the API purge grace past expiry, or this becomes the real bound and
# a staged bundle outlives the key that verifies it. The API side pins its own three, and
# its grace now carries the offset between a login and the packaging it keys -- a client
# retries from when the bundle was written, not from when the session began.
# Deliberately a week wider than that grace rather than equal to it: equal left no headroom, so
# widening the client's retry window reddened the API repo's test before a PR here could merge.
TOKEN_RETENTION_DAYS="${TOKEN_RETENTION_DAYS:-105}"
# Ruled 2026-10-08: ktp_net_sessions metrics are kept forever, identity for 90 days. 0 means
# keep identity forever -- and like UPLOAD_RETENTION_DAYS that guard has to sit at the sweep
# too, because INTERVAL 0 DAY resolves to NOW() and would blank the whole table.
NET_IDENTITY_RETENTION_DAYS="${NET_IDENTITY_RETENTION_DAYS:-90}"
# The 90 days the server's own net rows keep identity for, so a telemetry row never outlives the
# server row it is joined to. 0 = keep forever, guarded at the sweep like the two above it.
CONN_TELEMETRY_RETENTION_DAYS="${CONN_TELEMETRY_RETENTION_DAYS:-90}"
BATCH_SIZE="${BATCH_SIZE:-10000}"
# Touched only after every sweep finished. The log's mtime moves on a run that
# aborts too, so it cannot say the sweep succeeded.
AC_RETENTION_STAMP="${AC_RETENTION_STAMP:-/var/lib/ktp-ac-retention/last-success}"
# Where the last completed sweep 5 says the next one may start. Rows are written within
# minutes of their ts (tail-window replays only), so nothing new lands below it. A backfill
# of old logs would: run once with NET_INTERVALS_FULL_SWEEP=1 after one.
NET_INTERVALS_FLOOR="${NET_INTERVALS_FLOOR:-$(dirname "$AC_RETENTION_STAMP")/net-intervals-floor}"
NET_INTERVALS_FULL_SWEEP="${NET_INTERVALS_FULL_SWEEP:-0}"
DRY_RUN="${DRY_RUN:-0}"
# Only an exact 0 deletes: DRY_RUN=true or DRY_RUN=yes must never read as "go".
case "$DRY_RUN" in 0|1) ;; *) echo "DRY_RUN must be 0 or 1, got '$DRY_RUN'; refusing" >&2; exit 2 ;; esac

ts() { date '+%Y-%m-%d %H:%M:%S'; }

# ⛔ 0 MEANS OPPOSITE THINGS TO THE TWO FAMILIES OF SWEEP ABOVE, AND ONLY ONE FAMILY IS
# GUARDED. UPLOAD_ and NET_IDENTITY_RETENTION_DAYS are wrapped in their own test at the sweep,
# so 0 there is a documented hold. WEAPON_ and TOKEN_RETENTION_DAYS go straight into
# `INTERVAL ${n} DAY`, where 0 resolves to NOW() and deletes every row up to now -- succeeding,
# and logging a count like any ordinary night. A NEGATIVE is worse still: NOW() - INTERVAL -5
# DAY is five days in the FUTURE, so it takes rows that have not aged at all.
#
# Neither of those two has a hold to express, so there is no value of theirs that should mean
# "off" and nothing for a comment to warn about. They are required to be positive here, before
# any sweep runs, rather than part-way through one -- a refusal after sweep 2 has deleted is
# not a refusal.
#
# ⚠ The hazard was the ADJACENCY, not any ruled value: the ruled `WEAPON_RETENTION_DAYS=36500`
# sits directly beneath a comment block saying 0 is inert, which is true of uploads and false
# of weapons. A comment cannot refuse.
require_positive_days() {
    if [[ ! "$2" =~ ^-?[0-9]+$ ]]; then
        echo "[$(ts)] ac-retention: FATAL $1='$2' is not an integer; refusing to sweep" >&2
        exit 2
    fi
    if [ "$2" -le 0 ]; then
        echo "[$(ts)] ac-retention: FATAL $1=$2 would delete every row up to now, and this sweep has no OFF switch; set a positive horizon (36500 is the ruled hold)" >&2
        exit 2
    fi
}

# The two that DO accept 0. Checked for shape only, so a typo names itself instead of reaching
# `[ "$x" -le 0 ]` and dying as a bare bash "integer expression expected" with no variable name.
require_integer_days() {
    if [[ ! "$2" =~ ^-?[0-9]+$ ]]; then
        echo "[$(ts)] ac-retention: FATAL $1='$2' is not an integer; refusing to sweep" >&2
        exit 2
    fi
}

require_integer_days UPLOAD_RETENTION_DAYS "${UPLOAD_RETENTION_DAYS}"
require_integer_days NET_IDENTITY_RETENTION_DAYS "${NET_IDENTITY_RETENTION_DAYS}"
require_integer_days CONN_TELEMETRY_RETENTION_DAYS "${CONN_TELEMETRY_RETENTION_DAYS}"
require_positive_days WEAPON_RETENTION_DAYS "${WEAPON_RETENTION_DAYS}"
require_positive_days TOKEN_RETENTION_DAYS "${TOKEN_RETENTION_DAYS}"

# Declared once so the DRY_RUN count and the sweep can never describe different rows.
net_identity_where="ts < NOW() - INTERVAL ${NET_IDENTITY_RETENTION_DAYS} DAY AND steam_id <> ''"

# Every player-name column of ktp_net_intervals, as read from information_schema on the
# data server; a column added there and not here keeps its names forever.
NET_INTERVAL_NAME_COLUMNS="lagcomp_first_name latency_worst_name jitter_worst_name
    maxunlag_excess_worst_name shadow_worst_name drops_worst_name latzero_worst_name
    updates_worst_name loss_worst_name subinterval_worst_name synth_worst_name
    interp_diff_worst_name"
net_interval_set="" net_interval_named=""
for c in $NET_INTERVAL_NAME_COLUMNS; do
    net_interval_set="${net_interval_set:+$net_interval_set, }$c = NULL"
    net_interval_named="${net_interval_named:+$net_interval_named OR }$c IS NOT NULL"
done
# A floor that is missing or not a plain DATETIME means a full sweep, never a guess.
net_interval_floor=""
if [ "$NET_INTERVALS_FULL_SWEEP" != "1" ] && [ -f "$NET_INTERVALS_FLOOR" ]; then
    net_interval_floor=$(head -c 64 "$NET_INTERVALS_FLOOR" | tr -d '\n')
    if ! [[ "$net_interval_floor" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}\ [0-9]{2}:[0-9]{2}:[0-9]{2}$ ]]; then
        echo "[$(ts)] ac-retention: WARN ignoring unreadable floor in $NET_INTERVALS_FLOOR; full net_intervals sweep" >&2
        net_interval_floor=""
    fi
fi
net_interval_where="ts < NOW() - INTERVAL ${NET_IDENTITY_RETENTION_DAYS} DAY AND (${net_interval_named})"
[ -n "$net_interval_floor" ] && net_interval_where="ts >= '${net_interval_floor}' AND ${net_interval_where}"

# The per-client slice and the declared-settings tables carry the same two identity
# columns as ktp_net_sessions and take the same predicate. They are created by an
# operator-applied migration in another repo, so their presence is a runtime fact:
# a one-row probe, not information_schema, because the test harness's fake mysql
# knows SELECT and nothing else.
NET_CLIENT_TABLES="ktp_net_clients ktp_client_settings"
table_present() { mysql hlstatsx -N -e "SELECT 1 FROM $1 LIMIT 1" >/dev/null 2>&1; }

# Sweep 7. Both cutoffs are read ONCE, as literals, so the samples pass and the sessions pass
# describe the same rows: a NOW() that moved between them would delete a session whose samples
# the first pass never selected, and those samples would then match nothing, ever.
# server_now_utc holds UTC digits and the DB clock is ET, so it is compared with UTC_TIMESTAMP();
# ingested_at is a TIMESTAMP on the DB clock and takes NOW().
CT_SESSIONS="ktp_ac_conn_telemetry_sessions"
CT_SAMPLES="ktp_ac_conn_telemetry_samples"
# A one-row probe of the COLUMN, not the table: the table exists since migration 136, and this
# sweep needs 165's server_now_utc and its index.
conn_telemetry_ready() {
    mysql hlstatsx -N -e "SELECT server_now_utc FROM ${CT_SESSIONS} LIMIT 1" >/dev/null 2>&1 \
        && table_present "$CT_SAMPLES"
}
# Echoes the WHERE clause over the sessions table, or nothing when a cutoff did not read back as
# a plain DATETIME, in which case the caller skips rather than guessing.
conn_telemetry_where() {
    local utc_cutoff db_cutoff
    utc_cutoff=$(mysql hlstatsx -N -e "SELECT UTC_TIMESTAMP() - INTERVAL ${CONN_TELEMETRY_RETENTION_DAYS} DAY")
    db_cutoff=$(mysql hlstatsx -N -e "SELECT NOW() - INTERVAL ${CONN_TELEMETRY_RETENTION_DAYS} DAY")
    local shape='^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$'
    [[ "$utc_cutoff" =~ $shape && "$db_cutoff" =~ $shape ]] || return 0
    # One index (idx_ct_server_now) serves both legs: NULL sorts first, so the range is [NULL, cutoff).
    echo "server_now_utc < '${utc_cutoff}' OR (server_now_utc IS NULL AND ingested_at < '${db_cutoff}')"
}

# The ruled hold puts the cutoff before 1970, which a TIMESTAMP column cannot hold, so MySQL
# drops idx_ingested and scans the whole table to delete nothing. MIN() is read off the index.
has_rows_older_than() {
    [ "$(mysql hlstatsx -N -e "SELECT COALESCE(MIN($2) < NOW() - INTERVAL $3 DAY, 0) FROM $1")" = "1" ]
}

# ── 1. Upload day-dirs ────────────────────────────────────────────────
# 0 or unset means RETAIN EVERYTHING. The guard has to be HERE, not only in the
# default: "-0 days" resolves to TODAY, so a bare default of 0 would sweep the
# entire archive rather than none of it.
# Directory tested first and separately: one combined guard called the store
# missing whenever retention was merely off, and the two need opposite responses.
# Both messages interpolate, so grep the format string — the rendered phrase
# returns zero on a script that plainly emits it, and reads as "not in the file".
if [ ! -d "$UPLOADS_DIR" ]; then
    echo "[$(ts)] ac-retention: WARN $UPLOADS_DIR missing; skipping upload sweep" >&2
elif [ "${UPLOAD_RETENTION_DAYS}" -le 0 ]; then
    echo "[$(ts)] ac-retention: upload sweep is off (UPLOAD_RETENTION_DAYS=${UPLOAD_RETENTION_DAYS}); retaining all bundles"
else
    cutoff=$(date -d "-${UPLOAD_RETENTION_DAYS} days" '+%Y-%m-%d')
    swept=0
    for d in "$UPLOADS_DIR"/????-??-??; do
        [ -d "$d" ] || continue
        day=$(basename "$d")
        # Lexicographic compare works for ISO dates.
        if [[ "$day" < "$cutoff" ]]; then
            # SQL-escape single quotes (defensive; the fixed uploads path has none).
            esc=${d//\'/\'\'}
            if [ "$DRY_RUN" = "1" ]; then
                n=$(mysql hlstatsx -N -e "SELECT COUNT(*) FROM ktp_ac_sessions WHERE zip_path LIKE '${esc}/%';")
                echo "[$(ts)] DRY_RUN: would delete $d ($(du -sh "$d" 2>/dev/null | cut -f1)) and NULL ${n} zip_path(s)"
            else
                rm -rf -- "$d"
                # Reconcile the DB: the session row lives forever but its ZIP is now
                # gone, so clear zip_path. Otherwise GET /api/mybundles reports
                # available:true for a bundle whose file no longer exists — the
                # detail/download routes 410 on the file stat, but the LIST derives
                # availability from this column alone.
                mysql hlstatsx -e "UPDATE ktp_ac_sessions SET zip_path = NULL WHERE zip_path LIKE '${esc}/%';"
            fi
            swept=$((swept + 1))
        fi
    done
    echo "[$(ts)] ac-retention: uploads swept ${swept} day-dir(s) older than ${cutoff}"
fi

# ── 2 + 3 + 4 + 5. DB rows, batched ───────────────────────────────────────
# Loops until a batch changes fewer than BATCH_SIZE rows. Each batch is its
# own statement so InnoDB commits between batches and replication/undo stays
# bounded. Every table here is InnoDB, so a batch takes row locks and readers
# are never blocked -- the bound that matters is undo size, not lock scope.
batched_write() {
    local label="$1" sql="$2" verb="$3"
    local total=0
    while :; do
        local changed
        changed=$(mysql hlstatsx -N -e "${sql} LIMIT ${BATCH_SIZE}; SELECT ROW_COUNT();" | tail -1)
        total=$((total + changed))
        [ "$changed" -lt "$BATCH_SIZE" ] && break
        sleep 1   # breathe between batches; HLStatsX shares this instance
    done
    echo "[$(ts)] ac-retention: ${label} ${verb} ${total} row(s)"
}

if [ "$DRY_RUN" = "1" ]; then
    for t in ktp_ac_weapon_hits ktp_ac_weapon_switches; do
        if has_rows_older_than "$t" ingested_at "${WEAPON_RETENTION_DAYS}"; then
            mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: ${t#ktp_ac_} rows past ${WEAPON_RETENTION_DAYS}d: ', COUNT(*)) FROM ${t} WHERE ingested_at < NOW() - INTERVAL ${WEAPON_RETENTION_DAYS} DAY;"
        else
            echo "DRY_RUN: ${t#ktp_ac_} rows past ${WEAPON_RETENTION_DAYS}d: 0 (hold: nothing old enough)"
        fi
    done
    mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: expired tokens past ${TOKEN_RETENTION_DAYS}d: ', COUNT(*)) FROM ktp_ac_session_tokens  WHERE expires_at < NOW() - INTERVAL ${TOKEN_RETENTION_DAYS} DAY;"
    if [ "${NET_IDENTITY_RETENTION_DAYS}" -gt 0 ]; then
        mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: net_sessions identities past ${NET_IDENTITY_RETENTION_DAYS}d: ', COUNT(*)) FROM ktp_net_sessions WHERE ${net_identity_where};"
        mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: net_intervals identities past ${NET_IDENTITY_RETENTION_DAYS}d: ', COUNT(*)) FROM ktp_net_intervals WHERE ${net_interval_where};"
        for t in $NET_CLIENT_TABLES; do
            if table_present "$t"; then
                mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: ${t#ktp_} identities past ${NET_IDENTITY_RETENTION_DAYS}d: ', COUNT(*)) FROM ${t} WHERE ${net_identity_where};"
            else
                echo "DRY_RUN: ${t#ktp_} identity blanking skipped (table absent)"
            fi
        done
    else
        echo "DRY_RUN: net_sessions and net_intervals identity blanking is off (NET_IDENTITY_RETENTION_DAYS=0)"
    fi
    if [ "${CONN_TELEMETRY_RETENTION_DAYS}" -le 0 ]; then
        echo "DRY_RUN: conn_telemetry sweep is off (CONN_TELEMETRY_RETENTION_DAYS=${CONN_TELEMETRY_RETENTION_DAYS})"
    elif ! conn_telemetry_ready; then
        echo "DRY_RUN: conn_telemetry sweep skipped (server_now_utc absent: AC migration 165 not applied)"
    else
        ct_where=$(conn_telemetry_where)
        if [ -z "$ct_where" ]; then
            echo "DRY_RUN: conn_telemetry sweep skipped (cutoff did not read back as a DATETIME)"
        else
            mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: conn_telemetry sessions past ${CONN_TELEMETRY_RETENTION_DAYS}d: ', COUNT(*)) FROM ${CT_SESSIONS} WHERE ${ct_where};"
            mysql hlstatsx -N -e "SELECT CONCAT('DRY_RUN: conn_telemetry samples past ${CONN_TELEMETRY_RETENTION_DAYS}d: ', COUNT(*)) FROM ${CT_SAMPLES} WHERE session_id IN (SELECT session_id FROM ${CT_SESSIONS} WHERE ${ct_where});"
        fi
    fi
    exit 0
fi

for t in ktp_ac_weapon_hits ktp_ac_weapon_switches; do
    if has_rows_older_than "$t" ingested_at "${WEAPON_RETENTION_DAYS}"; then
        batched_write "${t#ktp_ac_}" "DELETE FROM ${t} WHERE ingested_at < NOW() - INTERVAL ${WEAPON_RETENTION_DAYS} DAY" deleted
    else
        echo "[$(ts)] ac-retention: ${t#ktp_ac_} hold: no row older than ${WEAPON_RETENTION_DAYS}d; deleted 0 row(s)"
    fi
done
batched_write "session_tokens"  "DELETE FROM ktp_ac_session_tokens  WHERE expires_at < NOW() - INTERVAL ${TOKEN_RETENTION_DAYS} DAY" deleted

# An UPDATE, not a DELETE: the metrics outlive the identity. The `steam_id <> ''` guard makes
# the batched loop COMPLETE as well as idempotent -- ROW_COUNT() counts rows CHANGED, so
# without it batch 2 re-selects rows it already blanked, reports 0, and stops early.
# net_intervals needs the same completeness guard: any name still set, or the loop stops early.
if [ "${NET_IDENTITY_RETENTION_DAYS}" -gt 0 ]; then
    batched_write "net_sessions identity" \
        "UPDATE ktp_net_sessions SET name = '', steam_id = '' WHERE ${net_identity_where}" blanked
    # Read before the sweep and a day wider than the horizon, so the next run's range
    # overlaps this one rather than meeting it at a NOW() that moved during the batches.
    next_floor=$(mysql hlstatsx -N -e "SELECT NOW() - INTERVAL $((NET_IDENTITY_RETENTION_DAYS + 1)) DAY")
    batched_write "net_intervals identity" \
        "UPDATE ktp_net_intervals SET ${net_interval_set} WHERE ${net_interval_where}" blanked
    mkdir -p "$(dirname "$NET_INTERVALS_FLOOR")"
    printf '%s\n' "$next_floor" > "$NET_INTERVALS_FLOOR"
    for t in $NET_CLIENT_TABLES; do
        if table_present "$t"; then
            batched_write "${t#ktp_} identity" \
                "UPDATE ${t} SET name = '', steam_id = '' WHERE ${net_identity_where}" blanked
        else
            echo "[$(ts)] ac-retention: ${t#ktp_} identity blanking skipped (table absent)"
        fi
    done
else
    echo "[$(ts)] ac-retention: net_sessions and net_intervals identity blanking is off (NET_IDENTITY_RETENTION_DAYS=0)"
fi

# A DELETE, unlike sweeps 4-6: the rows are the player's own opt-in data, not metrics with an
# identity attached. Samples first: a session row is the only way to reach its samples.
if [ "${CONN_TELEMETRY_RETENTION_DAYS}" -le 0 ]; then
    echo "[$(ts)] ac-retention: conn_telemetry sweep is off (CONN_TELEMETRY_RETENTION_DAYS=${CONN_TELEMETRY_RETENTION_DAYS})"
elif ! conn_telemetry_ready; then
    echo "[$(ts)] ac-retention: conn_telemetry sweep skipped (server_now_utc absent: AC migration 165 not applied)"
else
    ct_where=$(conn_telemetry_where)
    if [ -z "$ct_where" ]; then
        echo "[$(ts)] ac-retention: WARN conn_telemetry sweep skipped (cutoff did not read back as a DATETIME)" >&2
    else
        batched_write "conn_telemetry samples" \
            "DELETE FROM ${CT_SAMPLES} WHERE session_id IN (SELECT session_id FROM ${CT_SESSIONS} WHERE ${ct_where})" deleted
        batched_write "conn_telemetry sessions" \
            "DELETE FROM ${CT_SESSIONS} WHERE ${ct_where}" deleted
    fi
fi

mkdir -p "$(dirname "$AC_RETENTION_STAMP")"
touch "$AC_RETENTION_STAMP"
echo "[$(ts)] ac-retention: done"
