#!/bin/bash
# =============================================================================
# KTP HLTV Demo Organization Script
# Organizes demos into: Hostname / MatchType (e.g., ATL1/ktp/)
# Runs nightly at 4:00 AM EST via cron
# Web accessible at: https://fastdl.ktpdod.com/demos/
# Exit: 0 clean, 1 a demo was not filed (move failed or name unrecognized),
#       2 the demo directory could not be read.
# =============================================================================

DEMO_DIR="${DEMO_DIR:-/home/hltvserver/hlds/dod}"
LOG_FILE="${LOG_FILE:-/var/log/ktp-demo-organize.log}"
DRY_RUN=false

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --dry-run) DRY_RUN=true; shift ;;
        *) shift ;;
    esac
done

log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# Convert full hostname to short code
get_short_hostname() {
    local hostname="$1"
    case "$hostname" in
        KTP_Atlanta_1|KTP-Atlanta-1) echo "ATL1" ;;
        KTP_Atlanta_2|KTP-Atlanta-2) echo "ATL2" ;;
        KTP_Atlanta_3|KTP-Atlanta-3) echo "ATL3" ;;
        KTP_Atlanta_4|KTP-Atlanta-4) echo "ATL4" ;;
        KTP_Atlanta_5|KTP-Atlanta-5) echo "ATL5" ;;
        KTP_Dallas_1|KTP-Dallas-1) echo "DAL1" ;;
        KTP_Dallas_2|KTP-Dallas-2) echo "DAL2" ;;
        KTP_Dallas_3|KTP-Dallas-3) echo "DAL3" ;;
        KTP_Dallas_4|KTP-Dallas-4) echo "DAL4" ;;
        KTP_Dallas_5|KTP-Dallas-5) echo "DAL5" ;;
        ATL[0-9]) echo "$hostname" ;;
        DAL[0-9]) echo "$hostname" ;;
        DEN[0-9]) echo "$hostname" ;;
        *) echo "$hostname" | sed 's/KTP_//;s/KTP-//;s/_/-/g' | cut -c1-8 ;;
    esac
}

log "========== Demo Organization Started =========="
[ "$DRY_RUN" = true ] && log "DRY RUN MODE - No files will be moved"

cd "$DEMO_DIR" || { log "ERROR: Cannot access $DEMO_DIR"; exit 2; }

# Counters
moved=0
skipped=0
errors=0
auto_skipped=0
odd_skipped=0

# Process each .dem file in the root directory (not subdirs)
for demo in *.dem; do
    # Skip if no matches (glob didn't expand)
    [ -e "$demo" ] || continue

    matchtype=""
    hostname=""

    # NEW FORMAT (v0.10.59+): <matchtype>_<timestamp>-<shorthost>-<hltv_ts>-<map>.dem
    # Example: ktp_1768174986-ATL1-2601111843-dod_armory_b6.dem
    # With h1/h2: ktp_1768174986-ATL1_h1-2601111843-dod_armory_b6.dem
    if [[ "$demo" =~ ^([a-z0-9]+)_([0-9]+)-([A-Z]+[0-9]+)(_h[12])?-([0-9]+)-(.+)\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname="${BASH_REMATCH[3]}"

    # NEW FORMAT 1.3 (v0.10.59+): <matchtype>_1.3-<queueid>-<shorthost>-<hltv_ts>-<map>.dem
    # Example: 12man_1.3-5031-ATL2-2601122113-dod_thunder2.dem
    # With h1/h2: 12man_1.3-5031-ATL2_h1-2601122113-dod_thunder2.dem
    elif [[ "$demo" =~ ^([a-z0-9]+)_1\.3-([0-9]+)-([A-Z]+[0-9]+)(_h[12])?-([0-9]+)-(.+)\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname="${BASH_REMATCH[3]}"

    # NEW FORMAT 1.3 NON-STANDARD: <matchtype>_1.3-<textid>-<shorthost>-<hltv_ts>-<map>.dem
    # Example: 12man_1.3-confirm-ATL2-2601141753-dod_lennon5_b1.dem
    # Handles: confirm, rdy, abort, and other text identifiers instead of queue ID
    #
    # The id slot is ALPHANUMERIC, not letters-only: whatever the caller typed in
    # place of a queue ID lands here verbatim, and a mixed token like "12man" is
    # what stranded two ATL1 demos for two days. The double-host branch below
    # already allowed [0-9a-zA-Z] here; this branch disagreeing with it was the bug.
    elif [[ "$demo" =~ ^([a-z0-9]+)_1\.3-([0-9a-zA-Z]+)-([A-Z]+[0-9]+)(_h[12])?-([0-9]+)-(.+)\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname="${BASH_REMATCH[3]}"

    # DOUBLE-HOST: <matchtype>_<id>-<HOST>-<FRIENDLY>(_h[12])?-<hltv_ts>-<map>.dem
    # Example: 12man_1.3-6404-NY1-ATL1_h2-2608062130-dod_armory_b6.dem
    #
    # hltv-demo-renamer appends -<FRIENDLY> only when match_id does not already
    # end in it. Since 2026-08-06 its friendly lookup returns ATL1 for every
    # instance, so the guard never fires and every demo gains a second host
    # segment. 112 demos went unfiled before anyone noticed, because the
    # organizer reports "Skipped (unrecognized format)" and still exits 0.
    #
    # ⚠️ Take the host from the MATCH ID (group 5), never the trailing segment.
    # The trailing one is the wrong value that caused this; filing on it would
    # put every server's demos under ATL1.
    elif [[ "$demo" =~ ^([a-z0-9]+)_((1\.3-[0-9a-zA-Z]+)|([0-9]+))-([A-Z]+[0-9]+)-([A-Z]+[0-9]+)(_h[12])?-([0-9]+)-(.+)\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname="${BASH_REMATCH[5]}"
        if [ "${BASH_REMATCH[5]}" != "${BASH_REMATCH[6]}" ]; then
            log "Note: ${demo} carries mismatched hosts (match=${BASH_REMATCH[5]} friendly=${BASH_REMATCH[6]}); filing under ${BASH_REMATCH[5]}"
        fi

    # OLD FORMAT KTP: <matchtype>_KTP-<timestamp>-<map>-<fullhostname>-<hltv_ts>-<map>.dem
    # Example: ktp_KTP-1768359925-dod_anjou_a4-KTP_Dallas_3-2601132205-dod_anjou_a4.dem
    elif [[ "$demo" =~ ^([a-z0-9]+)_KTP-[0-9]+-[a-z0-9_]+-([A-Za-z_]+[0-9]+)-[0-9]+-[a-z0-9_]+\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname=$(get_short_hostname "${BASH_REMATCH[2]}")

    # OLD FORMAT 1.3: <matchtype>_1.3-<queueid>-<map>-<fullhostname>-<hltv_ts>-<map>.dem
    # Example: 12man_1.3-5037-dod_armory_b6-KTP_Atlanta_1-2601132203-dod_anzio.dem
    elif [[ "$demo" =~ ^([a-z0-9]+)_1\.3-[0-9]+-[a-z0-9_]+-([A-Za-z_]+[0-9]+)-[0-9]+-[a-z0-9_]+\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname=$(get_short_hostname "${BASH_REMATCH[2]}")

    # OLD FORMAT 1.3 NON-STANDARD: <matchtype>_1.3-<textid>-<map>-<fullhostname>-<hltv_ts>-<map>.dem
    # Handles: confirm, rdy, abort text identifiers in old format
    elif [[ "$demo" =~ ^([a-z0-9]+)_1\.3-[a-zA-Z]+-[a-z0-9_]+-([A-Za-z_]+[0-9]+)-[0-9]+-[a-z0-9_]+\.dem$ ]]; then
        matchtype="${BASH_REMATCH[1]}"
        hostname=$(get_short_hostname "${BASH_REMATCH[2]}")
    fi

    # If we matched a format, organize the file
    if [[ -n "$matchtype" && -n "$hostname" ]]; then
        # Build target path: hostname/matchtype/
        target_dir="demos/${hostname}/${matchtype}"
        target_path="${target_dir}/${demo}"

        if [ "$DRY_RUN" = true ]; then
            log "[DRY] Would move: $demo -> $target_path"
            ((moved++))
        else
            # Create directory structure if needed (with web-accessible permissions)
            mkdir -p "$target_dir"
            chown hltvserver:www-data "$target_dir"
            chmod 755 "$target_dir"

            if mv "$demo" "$target_path" 2>/dev/null; then
                # Set web-accessible permissions on the file
                chown hltvserver:www-data "$target_path"
                chmod 644 "$target_path"
                log "Moved: $demo -> $target_path"
                ((moved++))
            else
                log "ERROR: Failed to move $demo"
                ((errors++))
            fi
        fi
    else
        ((skipped++))
        # auto*.dem are HLTV's continuous recordings, not match demos. They are
        # SUPPOSED to be skipped, and logging each one as "unrecognized format"
        # is what hid the real failure: 112 match demos went unfiled for five
        # days inside ~450 lines of expected skips. Count them, name only the
        # ones that are actually wrong.
        case "$demo" in
            auto*) ((auto_skipped++)) ;;
            *) log "UNRECOGNIZED match demo (not filed): $demo"; ((odd_skipped++)) ;;
        esac
    fi
done

log "========== Demo Organization Complete =========="
log "Moved: $moved | Skipped: $skipped (auto: ${auto_skipped:-0}, UNRECOGNIZED: ${odd_skipped:-0}) | Errors: $errors"
if [ "${odd_skipped:-0}" -gt 0 ]; then
    log "WARNING: ${odd_skipped} match demo(s) were not filed. Their names do not match any known format -- they are NOT on the site."
fi

# Ensure parent directories have correct permissions for web access
if [ "$DRY_RUN" != true ] && [ -d "demos" ]; then
    chown hltvserver:www-data demos
    chmod 755 demos
    # Fix permissions on all hostname/matchtype directories
    find demos -type d -exec chown hltvserver:www-data {} \;
    find demos -type d -exec chmod 755 {} \;
fi

# Cleanup empty log if nothing happened
if [ $moved -eq 0 ] && [ $skipped -eq 0 ] && [ $errors -eq 0 ]; then
    log "No demos to process"
fi

# A failed move or an unfiled match demo is a demo missing from the site, so the
# caller has to see it; exit 0 here is what hid five days of unfiled demos.
if [ "$errors" -gt 0 ] || [ "${odd_skipped:-0}" -gt 0 ]; then
    exit 1
fi
exit 0
