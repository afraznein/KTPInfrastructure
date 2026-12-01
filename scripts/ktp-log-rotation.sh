#!/bin/bash
# =============================================================================
# KTP Game Server Log Rotation Script
# - Compresses AMXX plugin logs and LinuxGSM console/script logs after 30 days
# - Deletes them (compressed or not) after 60 days
# - Never touches the HLDS game logs (serverfiles/dod/logs): the stats pipeline
#   reads those and they have their own pruning.
# Runs weekly via cron. Writes its own log; the cron line must not append
# stdout to the same file, or every line is written twice.
#
# Exit: 0 done, 2 no instance directories found (nothing could be looked at).
# =============================================================================

LOG_FILE="${LOG_FILE:-$HOME/log/log-rotation.log}"
COMPRESS_DAYS="${COMPRESS_DAYS:-30}"
DELETE_DAYS="${DELETE_DAYS:-60}"
DRY_RUN=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --dry-run) DRY_RUN=true; shift ;;
        *) shift ;;
    esac
done

mkdir -p "$(dirname "$LOG_FILE")"

log() {
    local line
    line="$(date '+%Y-%m-%d %H:%M:%S') - $1"
    echo "$line" >> "$LOG_FILE"
    [ -t 1 ] && echo "$line"
    return 0
}

log "========== Log Rotation Started =========="
log "Compress after: $COMPRESS_DAYS days | Delete after: $DELETE_DAYS days"
[ "$DRY_RUN" = true ] && log "DRY RUN MODE - No changes will be made"

compressed=0
deleted=0
freed=0

# LinuxGSM's log/server is a symlink to the HLDS game logs; never follow one.
rotate_dir() {
    local dir="$1"
    [ -d "$dir" ] && [ ! -L "$dir" ] || return 0

    while IFS= read -r -d '' file; do
        size=$(stat -c%s "$file" 2>/dev/null || echo 0)
        if [ "$DRY_RUN" = true ]; then
            log "[DRY] Would delete: $file ($((size/1024))KB)"
        else
            rm -f -- "$file" && log "Deleted: $file ($((size/1024))KB)"
        fi
        deleted=$((deleted + 1))
        freed=$((freed + size))
    done < <(find "$dir" -type f \( -name '*.log' -o -name '*.log.gz' \) -mtime +"$DELETE_DAYS" -print0 2>/dev/null)

    while IFS= read -r -d '' file; do
        size=$(stat -c%s "$file" 2>/dev/null || echo 0)
        if [ "$DRY_RUN" = true ]; then
            log "[DRY] Would compress: $file ($((size/1024))KB)"
        else
            gzip -- "$file" && log "Compressed: $file ($((size/1024))KB)"
        fi
        compressed=$((compressed + 1))
    done < <(find "$dir" -type f -name '*.log' -mtime +"$COMPRESS_DAYS" -print0 2>/dev/null)
}

instances=0
for inst in "$HOME"/dod-[0-9]*/; do
    [ -d "$inst" ] || continue
    instances=$((instances + 1))
    rotate_dir "${inst}serverfiles/dod/addons/ktpamx/logs"
    rotate_dir "${inst}log/console"
    rotate_dir "${inst}log/script"
done

# Truncate monitor.log if larger than 50MB (keep last 10000 lines)
MONITOR_LOG="$HOME/log/monitor.log"
if [ -f "$MONITOR_LOG" ]; then
    size=$(stat -c%s "$MONITOR_LOG" 2>/dev/null || echo 0)
    if [ "$size" -gt 52428800 ]; then
        if [ "$DRY_RUN" = true ]; then
            log "[DRY] Would truncate monitor.log ($((size/1024/1024))MB -> keep last 10000 lines)"
        else
            tail -n 10000 "$MONITOR_LOG" > "$MONITOR_LOG.tmp" && mv "$MONITOR_LOG.tmp" "$MONITOR_LOG"
            new_size=$(stat -c%s "$MONITOR_LOG" 2>/dev/null || echo 0)
            log "Truncated monitor.log: $((size/1024/1024))MB -> $((new_size/1024/1024))MB"
            freed=$((freed + size - new_size))
        fi
    fi
fi

log "========== Log Rotation Complete =========="
log "Instances: $instances | Compressed: $compressed | Deleted: $deleted | Space freed: $((freed/1024/1024))MB"

if [ "$instances" -eq 0 ]; then
    log "No instance directories under $HOME -- nothing was rotated"
    exit 2
fi
exit 0
