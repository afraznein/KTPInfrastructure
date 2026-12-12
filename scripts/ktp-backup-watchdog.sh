#!/bin/bash
# KTP backup watchdog.
#
# WHY THIS EXISTS. /opt/ktp-backup.sh guards everything about the dump it takes --
# it gates the retention prune on a verified-good dump, rejects a suspiciously small
# file, and keeps the password out of `ps`. None of that guards a run that never
# happens: cron firing nothing produces no output, so a silence and a success were
# indistinguishable. A scheduled run went missing on 2026-08-16 and nothing noticed
# until the archive was measured by hand five days later.
#
# It also checks that EVERY database landed, not just that something did. The old
# script named one database out of three, exited 0, and logged "Backup complete" --
# so "a backup ran" was never evidence that a given database was in it.

set -uo pipefail
# Severity/colour canon. Deploy ktp-alert-routing.sh beside this script; a
# partial deploy must fail loudly here, not post the wrong colour or nothing.
. "$(dirname "${BASH_SOURCE[0]}")/ktp-alert-routing.sh" || {
    echo "FATAL: ktp-alert-routing.sh not found beside $0 — deploy it first" >&2; exit 3; }

HEARTBEAT="${KTP_BACKUP_HEARTBEAT:-/var/lib/ktp-backup-lastrun}"
BACKUP_DIR="${KTP_BACKUP_DIR:-/opt/backups}"
CONF="${KTP_BACKUP_RELAY_CONF:-/etc/ktp/discord-relay.conf}"
OFFSITE_CONF="${KTP_OFFSITE_CONF:-/etc/ktp/offsite.conf}"
OFFSITE_TIMEOUT="${KTP_OFFSITE_CHECK_TIMEOUT:-300}"
MAX_AGE_HOURS="${KTP_BACKUP_MAX_AGE_HOURS:-192}"   # weekly schedule + 24h grace
DATABASES="hlstatsx hlstatsx_lan ktp_lan"

problems=()

# --- 1. did the job run at all? ---
if [ ! -f "$HEARTBEAT" ]; then
    problems+=("Heartbeat file is missing entirely -- the backup has not completed successfully since the watchdog was installed.")
else
    age_h=$(( ( $(date +%s) - $(stat -c %Y "$HEARTBEAT") ) / 3600 ))
    if [ "$age_h" -gt "$MAX_AGE_HOURS" ]; then
        problems+=("Last successful backup was ${age_h}h ago (limit ${MAX_AGE_HOURS}h). Expected weekly, Sundays 03:00.")
    fi
fi

# --- 2. does every database have a recent dump? ---
# Checked per database, because a partial run is the failure that reads as success.
# ${db}_[0-9]* NOT ${db}_*: the dump names are <db>_<YYYYMMDD>_<HHMMSS>, and
# `hlstatsx_*` also matches `hlstatsx_lan_*`. With `ls -t | head -1` that
# silently returned the LAN dump when checking hlstatsx -- so the check passed
# on a file belonging to a different database. The date anchor is what makes
# the prefix unambiguous.
for db in $DATABASES; do
    newest=$(ls -t "$BACKUP_DIR"/${db}_[0-9]*.sql.gz 2>/dev/null | head -1)
    if [ -z "$newest" ]; then
        problems+=("No dump of any age exists for \`${db}\`.")
        continue
    fi
    d_age_h=$(( ( $(date +%s) - $(stat -c %Y "$newest") ) / 3600 ))
    if [ "$d_age_h" -gt "$MAX_AGE_HOURS" ]; then
        problems+=("Newest \`${db}\` dump is ${d_age_h}h old ($(basename "$newest")).")
    fi
    # A dump that exists but is a stub passes every -f/-s test.
    sz=$(stat -c %s "$newest")
    if [ "$sz" -lt 1024 ]; then
        problems+=("Newest \`${db}\` dump is only ${sz} bytes -- almost certainly empty.")
    fi
done

# --- 2b. the config archive, which the backup now fails on rather than half-writes ---
newest=$(ls -t "$BACKUP_DIR"/configs_[0-9]*.tar.gz 2>/dev/null | head -1)
if [ -z "$newest" ]; then
    problems+=("No config archive (\`configs_*.tar.gz\`) of any age exists.")
else
    c_age_h=$(( ( $(date +%s) - $(stat -c %Y "$newest") ) / 3600 ))
    if [ "$c_age_h" -gt "$MAX_AGE_HOURS" ]; then
        problems+=("Newest config archive is ${c_age_h}h old ($(basename "$newest")).")
    fi
    sz=$(stat -c %s "$newest")
    if [ "$sz" -lt 1024 ]; then
        problems+=("Newest config archive is only ${sz} bytes -- almost certainly empty.")
    fi
fi

# --- 3. did the offsite copy actually land? ---
# This replaced a standing note that said nothing leaves the host. That stopped
# being true on 2026-08-22, and a note describing a fixed gap is worse than no
# note: it reads as a known limitation rather than a stale line.
#
# Checked by ASKING THE FAR SIDE for the newest dump by name. A local success
# says the dump exists here; only the remote answers whether it exists there.
if [ ! -f "$OFFSITE_CONF" ]; then
    problems+=("Offsite config \`$OFFSITE_CONF\` is missing -- nothing is being shipped off this host.")
else
    # shellcheck source=/dev/null
    . "$OFFSITE_CONF"
    if [ -z "$(printf '%s' "${KTP_OFFSITE_HOSTS:-}${KTP_OFFSITE_RSYNC_HOSTS:-}" | tr -d '[:space:]')" ]; then
        problems+=("Offsite config \`$OFFSITE_CONF\` names no targets -- no offsite copy is being checked.")
    fi
    for H in ${KTP_OFFSITE_HOSTS:-}; do
        if ! ssh -o BatchMode=yes -o ConnectTimeout=8 "$H" true 2>/dev/null; then
            # Unreachable is its own finding. A target we cannot reach is not a
            # target that has the data -- do not let it read as "no news".
            problems+=("Offsite target \`${H##*@}\` is UNREACHABLE -- cannot confirm anything is there.")
            continue
        fi
        for db in $DATABASES; do
            newest=$(ls -t "$BACKUP_DIR"/${db}_[0-9]*.sql.gz 2>/dev/null | head -1)
            [ -n "$newest" ] || continue   # already reported by check 2
            base=$(basename "$newest")
            if ! ssh -o BatchMode=yes -o ConnectTimeout=8 "$H"                  "[ -f '${KTP_OFFSITE_DB_DIR:-/nonexistent}/$base' ]" 2>/dev/null; then
                problems+=("Newest \`${db}\` dump (\`$base\`) is NOT on \`${H##*@}\`.")
            fi
        done
    done

    # Shell-less targets (the storage box) cannot run `[ -f ]`: list the directory and judge each
    # newest dump by presence, size and mtime. Not `rsync -ani`, whose itemize lines include
    # permission-only differences (644 there, 600 here), which read as missing dumps.
    if [ -n "${KTP_OFFSITE_RSYNC_HOSTS:-}" ]; then
        rsync_dir="${KTP_OFFSITE_RSYNC_DB_DIR:-${KTP_OFFSITE_DB_DIR:-}}"
        if [ -z "${KTP_OFFSITE_RSYNC_RSH:-}" ] || [ -z "$rsync_dir" ]; then
            problems+=("rsync-only offsite targets are configured without KTP_OFFSITE_RSYNC_RSH or a destination dir, so their copies were NOT checked.")
        else
            for H in $KTP_OFFSITE_RSYNC_HOSTS; do
                out=$(timeout --kill-after=10 "$OFFSITE_TIMEOUT" rsync --list-only -e "$KTP_OFFSITE_RSYNC_RSH" \
                      "$H:$rsync_dir/" 2>&1)
                rc=$?
                if [ "$rc" -ne 0 ]; then
                    problems+=("Offsite target \`${H##*@}\` (rsync-only) did not answer (rsync exit $rc) -- cannot confirm the newest dumps arrived.")
                    continue
                fi
                declare -A remote=()
                while read -r perms rsize rday rtime rname; do
                    case "$perms" in -*) ;; *) continue ;; esac   # regular files only
                    [ -n "${rname:-}" ] || continue
                    # Size carries digit separators (2,015,175,193); the time is client-local.
                    repoch=$(date -d "${rday//\//-} $rtime" +%s 2>/dev/null) || repoch=""
                    remote["$rname"]="${rsize//[^0-9]/} $repoch"
                done <<< "$out"
                for db in $DATABASES; do
                    newest=$(ls -t "$BACKUP_DIR"/${db}_[0-9]*.sql.gz 2>/dev/null | head -1)
                    [ -n "$newest" ] || continue   # already reported by check 2
                    base=$(basename "$newest")
                    if [ -z "${remote[$base]+x}" ]; then
                        problems+=("Newest dump \`$base\` is NOT on \`${H##*@}\`.")
                        continue
                    fi
                    read -r rsize repoch <<< "${remote[$base]}"
                    lsize=$(stat -c %s "$newest")
                    lepoch=$(stat -c %Y "$newest")
                    if [ "$rsize" != "$lsize" ]; then
                        problems+=("Newest dump \`$base\` on \`${H##*@}\` is ${rsize} bytes, here ${lsize} -- incomplete or a different file.")
                    elif [ -z "$repoch" ] || [ $(( repoch > lepoch ? repoch - lepoch : lepoch - repoch )) -gt 1 ]; then
                        problems+=("Newest dump \`$base\` on \`${H##*@}\` has mtime $(date -d "@${repoch:-0}" '+%F %T' 2>/dev/null), here $(date -d "@$lepoch" '+%F %T') -- not the copy taken here.")
                    fi
                done
                unset remote
            done
        fi
    fi
fi

if [ ${#problems[@]} -eq 0 ]; then
    echo "$(date -Is) backup watchdog: OK (all ${DATABASES// /, } current)"
    exit 0
fi

echo "$(date -Is) backup watchdog: ${#problems[@]} PROBLEM(S)"
for p in "${problems[@]}"; do echo "  - $p"; done

# --- alert ---
if [ ! -f "$CONF" ]; then
    echo "  (cannot alert: $CONF missing)"
    exit 1
fi
# shellcheck disable=SC1090
source "$CONF"

CHANNEL="${PERF_ALERT_CHANNEL:-}"
if [ -z "$CHANNEL" ] || [ -z "${RELAY_URL:-}" ] || [ -z "${AUTH_SECRET:-}" ]; then
    echo "  (cannot alert: relay URL, secret or channel unset)"
    exit 1
fi

desc=""
for p in "${problems[@]}"; do desc="${desc}- ${p}\\n"; done

payload=$(cat <<EOF
{
  "channelId": "$CHANNEL",
  "embeds": [{
    "title": "Backup watchdog: ${#problems[@]} problem(s)",
    "description": "$desc",
    "color": $KTP_RED,
    "footer": { "text": "neindataatl - $(date -u +%Y-%m-%dT%H:%M:%SZ)" }
  }]
}
EOF
)

if curl -sS --fail --connect-timeout 10 --max-time 30 -X POST "$RELAY_URL" \
    -H "X-Relay-Auth: $AUTH_SECRET" \
    -H "Content-Type: application/json" \
    -d "$payload" >/dev/null; then
    echo "  (alert sent)"
else
    echo "  (alert NOT delivered: the relay refused or did not answer)"
fi
exit 1
