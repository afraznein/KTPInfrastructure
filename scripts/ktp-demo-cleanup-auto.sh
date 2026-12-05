#!/bin/bash
# KTP HLTV root-level auto-* demo cleanup
#
# The hltv-demo-renamer.service handles auto-*.dem -> canonical filename within
# seconds of MATCH_WINDOW_CLOSE. This cleanup catches the leftovers:
#   - Recordings during dead time (no match active) — the bulk of volume since
#     KTPHLTVRecorder 1.7.0 F+A architecture (always-on recording, activated
#     2026-04-29). At 24 active HLTV instances, dead-time recordings accrete
#     at ~75 GB/day fleet-wide.
#   - Files the renamer never claimed (renamer downtime past grace,
#     malformed plugin log, parser miss, etc.)
#
# ktp-demo-retention.sh only sweeps demos/<friendly>/<matchtype>/*.dem; root
# is its blind spot. This script fills it.
#
# Cron: /etc/cron.d/ktp-demo-cleanup-auto -- runs every 30 min.
#
# Threshold: anything matching auto*.dem at root older than 6 hours.
# 6h covers a full DoD match plus renamer-recovery grace; renamer normally
# renames within seconds of MATCH_WINDOW_CLOSE. Safety interlocks (2026-07-07):
# the renamer unit carries OnFailure=ktp-systemd-alert@%n and sits in the
# hourly health check's CRITICAL_SERVICES, and THIS script refuses to delete
# while the renamer is not active — a dead renamer must never mean match
# demos age past 6h and get silently purged.
#
# Pre-F+A this script ran daily with a 7-day threshold (deployed 2026-04-29);
# F+A activation the same day flipped the accumulation curve and required the
# tighter cadence + threshold. Retuned 2026-05-03 after the 100%-disk incident.

set -euo pipefail

DEMOS_DIR="${DEMOS_DIR:-/home/hltvserver/hlds/dod}"
AGE_MINUTES="${AGE_MINUTES:-360}"
# Renamer must have completed a poll AND actually read every host this recently.
# Poll cadence is 30s, so 1800 is 60 missed cycles -- long enough that a blip
# never blocks the sweep, short enough that demos are still inside the 360m
# deletion threshold when it does.
RENAMER_STATE_FILE="${RENAMER_STATE_FILE:-/var/lib/hltv-demo-renamer/state.json}"
READ_STALE_SEC="${READ_STALE_SEC:-1800}"
# Every region the renamer tails. A region with no stamp has never been read,
# which is the same as stale; the renamer's own expected_regions list is added on.
EXPECTED_REGIONS="${EXPECTED_REGIONS:-ATL CHI DAL DEN NY}"
DRY_RUN="${DRY_RUN:-0}"
# Only an exact 0 deletes: DRY_RUN=true or DRY_RUN=yes must never read as "go".
case "$DRY_RUN" in 0|1) ;; *) echo "DRY_RUN must be 0 or 1, got '$DRY_RUN'; refusing" >&2; exit 2 ;; esac

ts() { date '+%Y-%m-%d %H:%M:%S'; }

[ -d "$DEMOS_DIR" ] || { echo "[$(ts)] ERROR: $DEMOS_DIR missing" >&2; exit 1; }

# Interlock: never sweep while the renamer is down — unrenamed MATCH demos
# would be indistinguishable from dead-time recordings and get purged. Skipping
# is cheap (30-min cadence, ~1.6 GB/sweep of backlog); losing a league demo
# isn't. The health check + OnFailure alert page the renamer outage itself.
renamer_state=$(systemctl is-active hltv-demo-renamer.service 2>/dev/null || true)
if [ "$renamer_state" != "active" ]; then
    echo "[$(ts)] auto-cleanup: SKIPPED — hltv-demo-renamer is '$renamer_state' (deleting now could purge unrenamed match demos)" >&2
    exit 0
fi

# is-active is NOT sufficient, and on 2026-08-25 that cost 23 match halves. The
# renamer wedged on a half-open SSH session and stayed "active" for 53h; this
# interlock passed, the sweep ran, and every unrenamed demo was purged -- the
# exact outcome the interlock above exists to prevent.
#
# So also require that the renamer actually READ every host recently. Liveness
# alone still is not enough: the poll loop can iterate while all five SSH
# sessions fail, which rewrites state.json on schedule and so satisfies a
# watchdog and an mtime check while seeing no match windows at all.
#
# Fails SAFE in every direction -- unreadable, unparseable, or missing stamps
# all skip the sweep. Skipping costs disk; deleting costs league demos.
read_check=$(python3 - "$RENAMER_STATE_FILE" "$READ_STALE_SEC" "$EXPECTED_REGIONS" <<'PY' 2>/dev/null || echo "ERROR unreadable"
import json, sys, time
try:
    state = json.load(open(sys.argv[1]))
    stamps = state.get("last_read_ok", {})
    expected = set(sys.argv[3].split()) | set(state.get("expected_regions") or [])
except Exception as e:
    print("ERROR %s" % type(e).__name__); raise SystemExit
if state.get("oldest_unread_log"):
    # A fresh stamp says the renamer is reading now, not that it caught up.
    print("UNREAD %s" % state["oldest_unread_log"]); raise SystemExit
if not stamps:
    # Pre-upgrade renamer, or one that has never completed a clean pass.
    print("ERROR no-last_read_ok"); raise SystemExit
if not expected:
    print("ERROR no-expected-regions"); raise SystemExit
now, limit = time.time(), int(sys.argv[2])
stale = sorted(r for r in expected | set(stamps)
               if r not in stamps or now - stamps[r] > limit)
print("STALE %s" % ",".join(stale) if stale else "OK")
PY
)
if [ "$read_check" != "OK" ]; then
    echo "[$(ts)] auto-cleanup: SKIPPED — renamer is active but not reading cleanly ($read_check); unrenamed match demos may be present" >&2
    exit 0
fi

# Match files at root (no path separators) named auto*.dem.
# Only sweep root level — `find -maxdepth 1` excludes the organized subfolders.
mapfile -t targets < <(find "$DEMOS_DIR" -maxdepth 1 -type f -name 'auto*.dem' -mmin "+$AGE_MINUTES")

if [ "${#targets[@]}" -eq 0 ]; then
    echo "[$(ts)] auto-cleanup: nothing past ${AGE_MINUTES}m at root"
    exit 0
fi

total_bytes=0
for f in "${targets[@]}"; do
    sz=$(stat -c '%s' "$f" 2>/dev/null || echo 0)
    total_bytes=$((total_bytes + sz))
done

human_bytes() {
    awk -v b="$1" 'BEGIN{
        if (b>=1073741824) printf "%.2f GB", b/1073741824;
        else if (b>=1048576) printf "%.1f MB", b/1048576;
        else if (b>=1024) printf "%.1f KB", b/1024;
        else printf "%d B", b;
    }'
}

count="${#targets[@]}"
size_str=$(human_bytes "$total_bytes")

if [ "$DRY_RUN" = "1" ]; then
    echo "[$(ts)] DRY_RUN: would delete ${count} files / ${size_str} (>${AGE_MINUTES}m at root)"
    for f in "${targets[@]}"; do
        echo "  $(basename "$f")"
    done
    exit 0
fi

echo "[$(ts)] auto-cleanup: deleting ${count} files / ${size_str} (>${AGE_MINUTES}m at root)"
for f in "${targets[@]}"; do
    rm -f -- "$f"
done
echo "[$(ts)] auto-cleanup: done"
