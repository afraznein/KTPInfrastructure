#!/bin/bash
# Render the central ban list and hand it to the file distributor.
#
# Source of truth is the AC API. This only transports.
#
# /home/dod/distribute IS A LIVE DEPLOY PATH -- the watcher pushes anything that
# appears there to all 24 instances in about half a minute, including files you did not mean to
# leave behind (a sed backup and sed's own temp file were both replicated fleet-wide
# on 2026-08-06). So: build and validate entirely OUTSIDE the tree, and put exactly
# one finished file in, atomically.
#
# Exit codes (scripts/README.md): 0 published or unchanged; 1 refused a list that
# failed validation, crossed the shrink floor or exceeds the plugin's row cap,
# previous file kept; 2 could not fetch or publish; 3 could not read the admin key.
#
# SHRINK FLOOR. A well-formed response with far fewer rows would unban players on
# every instance within a minute. A drop to zero from a non-empty list, or a drop of
# more than KTP_BANLIST_SMALL_DROP rows (default 2) AND more than
# KTP_BANLIST_MAX_DROP_PCT percent, is refused until one run passes --allow-shrink
# (or KTP_BANLIST_ALLOW_SHRINK=1). The row allowance exists because on a short list
# a single revoke or expiry is already over the percentage.
set -uo pipefail

ALLOW_SHRINK="${KTP_BANLIST_ALLOW_SHRINK:-0}"
MAX_DROP_PCT="${KTP_BANLIST_MAX_DROP_PCT:-25}"
SMALL_DROP="${KTP_BANLIST_SMALL_DROP:-2}"
for arg in "$@"; do
    case "$arg" in
        --allow-shrink) ALLOW_SHRINK=1 ;;
        *) echo "usage: $0 [--allow-shrink]" >&2; exit 2 ;;
    esac
done
case "$MAX_DROP_PCT" in
    ''|*[!0-9]*) echo "KTP_BANLIST_MAX_DROP_PCT must be a whole number" >&2; exit 2 ;;
esac
case "$SMALL_DROP" in
    ''|*[!0-9]*) echo "KTP_BANLIST_SMALL_DROP must be a whole number" >&2; exit 2 ;;
esac

API="${KTP_BANLIST_API:-http://127.0.0.1:8088/api/admin/bans/distribution}"
SETTINGS="${KTP_BANLIST_SETTINGS:-/opt/ktp-ac-api/appsettings.json}"
DEST="${KTP_BANLIST_DEST:-/home/dod/distribute/addons/ktpamx/configs/ktp_ac_bans.ini}"
WORK="$(mktemp -d /tmp/ktp-banlist.XXXXXX)" || exit 2
trap 'rm -rf "$WORK"' EXIT
TMP="$WORK/list.ini"
LOG="${KTP_BANLIST_LOG:-/var/log/ktp-banlist.log}"

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG"; }

# The key reaches curl through a 600 header file, never argv: any local account can
# read another process's command line from /proc.
HDR="$WORK/admin.hdr"
if ! ( umask 077
       python3 - "$SETTINGS" > "$HDR" 2>/dev/null <<'PY'
import json, sys
key = json.load(open(sys.argv[1]))["AdminApiKey"]
if not isinstance(key, str) or not key or "\n" in key or "\r" in key:
    sys.exit(1)
print("X-Admin-Key: " + key)
PY
     ); then
    log "ABORT: could not read AdminApiKey"
    exit 3
fi

HTTP=$(curl -s -m 15 -o "$TMP" -w '%{http_code}' -H @"$HDR" "$API")
rm -f "$HDR"
if [ "$HTTP" != "200" ]; then
    log "ABORT: API returned HTTP $HTTP -- keeping the previously distributed list"
    exit 2
fi

# VALIDATE BEFORE PUBLISHING. The consumer already refuses a file whose terminator is
# missing or disagrees with the row count, but a truncated list must not be allowed to
# reach 24 instances in the first place: defence in depth, and it keeps the plugin's
# rejection path a genuine last resort rather than the normal case.
END_LINE=$(grep -m1 '^; END rows=' "$TMP")
if [ -z "$END_LINE" ]; then
    log "ABORT: rendered list has no terminator (truncated fetch?) -- not publishing"
    exit 1
fi
DECLARED=$(printf '%s' "$END_LINE" | sed -n 's/^; END rows=\([0-9]*\).*/\1/p')
ACTUAL=$(grep -c '^STEAM_' "$TMP")
if [ "$DECLARED" != "$ACTUAL" ]; then
    log "ABORT: terminator says $DECLARED rows, file has $ACTUAL -- not publishing"
    exit 1
fi

# KTPAdminAudit holds at most this many rows (MAX_AC_BANS) and keeps its previous list
# when a file is longer, so every instance would freeze with nothing upstream saying why.
# Checked before the unchanged test so an over-cap list already in place keeps failing.
MAX_ROWS=1024
if [ "$ACTUAL" -gt "$MAX_ROWS" ]; then
    log "REFUSED: list has $ACTUAL rows, over the $MAX_ROWS the plugin holds -- previous list kept"
    echo "refused: ban list has $ACTUAL rows, over the plugin's cap of $MAX_ROWS; previous list kept" >&2
    exit 1
fi

# Only publish on change. The watcher fires on every write, so an unconditional copy
# would push an identical file to 24 instances every single run.
#
# The comparison MASKS rendered_utc: the API stamps it with sub-second precision, so
# every render differs and an unmasked cmp could never match -- the guard was dead and
# published on all ~1440 runs a day. Do NOT "compare on generation" instead: a ban
# aging past expires_at changes the rendered rows while moving neither generation nor
# the revoked count, so that would suppress a real change.
if [ -f "$DEST" ] && cmp -s \
        <(sed 's/ rendered_utc=[^ ]*//' "$TMP") \
        <(sed 's/ rendered_utc=[^ ]*//' "$DEST"); then
    exit 0
fi

PREV=0
[ -f "$DEST" ] && PREV=$(grep -c '^STEAM_' "$DEST")
if [ "$ALLOW_SHRINK" != "1" ] && [ "$PREV" -gt 0 ]; then
    DROP=$(( PREV - ACTUAL ))
    if [ "$ACTUAL" -eq 0 ] || { [ "$DROP" -gt "$SMALL_DROP" ] && [ $(( DROP * 100 )) -gt $(( PREV * MAX_DROP_PCT )) ]; }; then
        log "REFUSED: list would shrink from $PREV to $ACTUAL rows (floor ${MAX_DROP_PCT}% beyond ${SMALL_DROP} rows) -- previous list kept; one run with --allow-shrink publishes it"
        echo "refused: ban list would shrink from $PREV to $ACTUAL rows; previous list kept" >&2
        exit 1
    fi
fi

GEN=$(sed -n 's/.*generation=\([0-9]*\).*/\1/p' "$TMP" | head -1)
# ONE rename, straight from the work dir into the tree. Do NOT stage inside the tree:
# the watcher fires on anything that appears there, so a two-step copy-then-rename
# distributes the temp file to all 24 instances as well -- observed doing exactly that
# on the first run of this script ("2 file(s) [.ktp_ac_bans.ini.staging, ...]").
# /tmp and /home are the same filesystem here, so this mv is a single atomic rename
# and produces exactly one event.
chmod 0644 "$TMP"
if ! mv -f "$TMP" "$DEST"; then
    log "ABORT: could not publish into the distribute tree"
    exit 2
fi
log "PUBLISHED generation=$GEN rows=$ACTUAL (was $PREV) -> $DEST"
