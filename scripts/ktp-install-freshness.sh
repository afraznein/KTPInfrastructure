#!/bin/bash
# Ask, on a schedule, whether what is installed on this host is what the repo
# holds -- `ktp-install --report --repo DIR --against-ref REF` -- and post only
# when the answer CHANGES.
#
# ✅ LIVE on the data server: installed, timer enabled, running daily. Editing
# this file is therefore a change to a running check, not to a proposal -- the
# header here said "NOT INSTALLED OR ENABLED" for weeks after it was turned on,
# which is the direction that gets a live unit broken by someone who believed it.
# docs/runbooks/INSTALL_FRESHNESS.md carries what it costs and requires.
#
# Two failures in this estate decided the shape, and both invert the obvious
# design:
#
#   1. A hung unit reads as `active`. hltv-demo-renamer sat "healthy" for 53h
#      with every demo in the window lost. So the alert is keyed on a durable
#      artifact this script writes -- $RESULT_FILE and its mtime -- and never on
#      the unit being up. If the run cannot produce that file, it produced
#      nothing, whatever systemd says.
#   2. A standing non-zero count re-fires forever and trains everyone past it.
#      10 paths are in DRIFT on the data server today and will be tomorrow. So
#      the alert is a SET TRANSITION: what entered the non-fresh set, what left
#      it. An unchanged set is silent no matter how large it is.
#
# And one inversion worth stating because it looks like a bug: a dirty estate
# exits 0. `ktp-install --report` exits 1 when anything is stale, and letting
# that fail the unit would fire the OnFailure alert on every single run. Unit
# failure here means the CHECK could not run; the estate's state is carried by
# the transition post and by $RESULT_FILE, not by the exit code.
#
# Exit: 0 the check ran (clean or not), 2 it could not run or is misconfigured,
# 3 it ran but the relay refused or never answered the transition post. Never 1:
# the fleet standard (scripts/README.md, "Exit codes") keeps 1 for a finding, and
# this unit delivers its findings as the transition post instead.
#
# A failed post is a unit failure, and it leaves $RESULT_FILE as it was: a
# change nobody was told about is not a completed run, so the stamp ages, the
# unit goes red, and the next run re-announces.

set -Eeuo pipefail

CONF="${KTP_INSTALL_FRESHNESS_CONF:-/etc/ktp/install-freshness.conf}"
[ -r "$CONF" ] && . "$CONF"

STATE_DIR="${STATE_DIR:-/var/lib/ktp-install-freshness}"
RESULT_FILE="${RESULT_FILE:-$STATE_DIR/last-run.json}"
REPORT_FILE="${REPORT_FILE:-$STATE_DIR/last-report.txt}"
STATE_FILE="${STATE_FILE:-$STATE_DIR/non-fresh.txt}"
KTP_INSTALL="${KTP_INSTALL:-/usr/local/bin/ktp-install}"
AGAINST_REF="${AGAINST_REF:-origin/main}"
# The deploy checkout, fetched and never pulled: the fetch below writes one
# remote-tracking ref, so the tree someone installs from does not move.
FRESHNESS_REPO="${FRESHNESS_REPO:-/opt/ktp-infra}"
# Daily timer. Two intervals of slack before a gap counts as "did not run",
# so an ordinary RandomizedDelaySec skew is not news and a missed day is.
MAX_GAP_SEC="${MAX_GAP_SEC:-172800}"
# No channel id in a public repo. The lane mapping supplies it; an unmapped
# lane with no ALERT_CHANNEL set in the conf is a hard error, never a guess.
ALERT_CHANNEL="${ALERT_CHANNEL:-}"

[ -f /etc/ktp/discord-relay.conf ] && . /etc/ktp/discord-relay.conf

ts() { date '+%Y-%m-%d %H:%M:%S'; }
die() { echo "[$(ts)] FATAL: $*" >&2; exit "${2:-2}"; }
# errexit alone would exit with the failing command's own status, often 1.
on_err() { echo "[$(ts)] FATAL: unexpected failure at line $1 (status $2); could not look" >&2; exit 2; }
trap 'on_err "$LINENO" "$?"' ERR

# A bare local ref would never be refreshed by a fetch, so it would read as
# fresh forever.
case "$AGAINST_REF" in
    ?*/?*) ref_remote="${AGAINST_REF%%/*}"; ref_branch="${AGAINST_REF#*/}" ;;
    *) die "AGAINST_REF must be <remote>/<branch>, got '$AGAINST_REF'" 2 ;;
esac
git check-ref-format "refs/heads/$ref_branch" \
    || die "AGAINST_REF branch '$ref_branch' is not a valid branch name" 2
[ -x "$KTP_INSTALL" ] || die "$KTP_INSTALL is not executable" 2
grep -q -- '--against-ref' "$KTP_INSTALL" \
    || die "$KTP_INSTALL predates --against-ref; install it before enabling this check" 2

_routing="$(dirname "${BASH_SOURCE[0]}")/ktp-alert-routing.sh"
[ -r "$_routing" ] || _routing=/usr/local/bin/ktp-alert-routing.sh
# FATAL, not a fallback. Unlike ktp-data-server-health.sh this is not the check
# that watches everything else, so a deploy-order slip should stop it rather
# than invent colours and a channel.
[ -r "$_routing" ] || die "alert routing helper not found; not guessing a channel" 2
# shellcheck source=scripts/ktp-alert-routing.sh
. "$_routing"

mkdir -p "$STATE_DIR" || die "cannot create $STATE_DIR"

# ── refresh the reference: fetch only, never checkout/merge/pull ───────────
[ -d "$FRESHNESS_REPO" ] || die "$FRESHNESS_REPO does not exist"
head_before="$(git -C "$FRESHNESS_REPO" rev-parse --verify -q HEAD)" \
    || die "$FRESHNESS_REPO is not a git repository with a HEAD"
# An explicit refspec, and --refmap= so git does not also apply the configured
# one: a refspec writing refs/heads/* would otherwise move local branches.
git -C "$FRESHNESS_REPO" fetch --quiet --no-tags --refmap= "$ref_remote" \
        "+refs/heads/$ref_branch:refs/remotes/$ref_remote/$ref_branch" \
    || die "fetch failed; a freshness check that could not refresh its reference must not report freshness"
head_after="$(git -C "$FRESHNESS_REPO" rev-parse --verify -q HEAD)" || head_after=""
[ "$head_after" = "$head_before" ] \
    || die "HEAD of $FRESHNESS_REPO moved during the check ($head_before -> ${head_after:-none}); something else is writing that checkout"
head_sha="$(git -C "$FRESHNESS_REPO" rev-parse --verify "$AGAINST_REF^{commit}")" \
    || die "$AGAINST_REF does not resolve in $FRESHNESS_REPO"

# ── run the report ─────────────────────────────────────────────────────────
# Its own status, not a pipeline's. `cmd | tee` reports tee's exit and every
# drift would read as a clean 0.
#
# ⛔ The SHA, not "$AGAINST_REF". The report now checks a remote-tracking ref
# against its remote itself, which is right for a hand run and wrong here: the
# fetch above already settled this ref, and re-resolving it would let a merge
# landing in the second between the two turn a healthy run red. Passing what we
# fetched makes the comparison deterministic, and the agreement check below is
# what proves the report used it.
set +e
trap - ERR
"$KTP_INSTALL" --report --repo "$FRESHNESS_REPO" --against-ref "$head_sha" > "$REPORT_FILE.partial" 2>&1
report_rc=$?
trap 'on_err "$LINENO" "$?"' ERR
set -e
if [ "$report_rc" -ne 0 ] && [ "$report_rc" -ne 1 ]; then
    # UNTRUSTED: no manifest, an unreadable one, a ref that will not resolve.
    # A check that could not run must fail the unit, not write a result.
    cat "$REPORT_FILE.partial" >&2
    rm -f "$REPORT_FILE.partial"
    die "report exited $report_rc (could not look); no result written"
fi
# Python exits 1 on an uncaught exception, which is also the report's "stale" code.
if grep -q '^Traceback (most recent call last):' "$REPORT_FILE.partial"; then
    cat "$REPORT_FILE.partial" >&2
    rm -f "$REPORT_FILE.partial"
    die "report exited $report_rc with a traceback (it crashed, it did not find drift); no result written"
fi
mv "$REPORT_FILE.partial" "$REPORT_FILE"

# ── did the report compare against the sha THIS run fetched? ───────────────
# The report states its baseline on line 1. Where it does, it must be the sha we
# passed -- a disagreement means the rows describe neither commit, which is fatal.
#
# ⛔ An ABSENT header is not fatal, and the asymmetry is deliberate: an installed
# ktp-install predating the baseline line cannot state one, and this script's own
# fetch is what makes its comparison sound. Dying there would take out a check
# that is working. It is recorded in the durable artifact instead, so a reader can
# tell which kind of run produced the result rather than inferring it.
baseline_stated=false
_baseline_line="$(head -1 "$REPORT_FILE")"
case "$_baseline_line" in
    baseline[[:space:]]*)
        _report_sha="$(printf '%s' "$_baseline_line" | awk '{print $3}')"
        [ "$_report_sha" = "$head_sha" ] \
            || die "report compared against $_report_sha, not the $head_sha this run fetched for $AGAINST_REF"
        baseline_stated=true ;;
esac

# ── the non-fresh set, one "STATE<TAB>path" line each, sorted ──────────────
# The baseline header is not a row: left in, it enters the non-fresh set on the
# first run and posts a transition about a line that is working as intended.
awk 'NR == 1 && $1 == "baseline" { next }
     $1 != "OK" && $1 != "TEMPLATED" && $1 != "CURRENT" && $1 != "OTHER-REPO" && $1 != "REMOVED" \
     { print $1 "\t" $2 }' "$REPORT_FILE" | sort > "$STATE_DIR/non-fresh.new"

previous_exists=0
[ -f "$STATE_FILE" ] && previous_exists=1
[ "$previous_exists" -eq 1 ] || : > "$STATE_FILE"

entered="$(comm -13 "$STATE_FILE" "$STATE_DIR/non-fresh.new")"
left="$(comm -23 "$STATE_FILE" "$STATE_DIR/non-fresh.new")"
n_now="$(wc -l < "$STATE_DIR/non-fresh.new" | tr -d ' ')"

# ── did it run? the leg a process-state check cannot answer ────────────────
gap_note=""
if [ -f "$RESULT_FILE" ]; then
    last_epoch="$(sed -n 's/.*"epoch":[[:space:]]*\([0-9]*\).*/\1/p' "$RESULT_FILE" | head -1)"
    if [ -n "$last_epoch" ]; then
        gap=$(( $(date +%s) - last_epoch ))
        if [ "$gap" -gt "$MAX_GAP_SEC" ]; then
            gap_note="no completed run for $(( gap / 3600 ))h before this one"
        fi
    fi
fi

# ── stage the durable artifact; it lands only once the run is complete ─────
# Complete means silent by design or posted. The transition state file follows
# the same rule, so a failed post re-announces rather than swallowing the change.
tally="$(awk '{print $1}' "$REPORT_FILE" | sort | uniq -c | awk '{printf "%s\"%s\":%s", (NR>1?",":""), $2, $1}')"
cat > "$RESULT_FILE.partial" <<EOF
{"iso":"$(date -Is)","epoch":$(date +%s),"ref":"$AGAINST_REF","ref_commit":"$head_sha",
 "report_exit":$report_rc,"baseline_stated":$baseline_stated,"non_fresh":$n_now,
 "entered":$(printf '%s' "$entered" | grep -c . || true),
 "left":$(printf '%s' "$left" | grep -c . || true),"tally":{$tally}}
EOF

if [ -z "$entered" ] && [ -z "$left" ] && [ -z "$gap_note" ]; then
    echo "[$(ts)] no change: $n_now non-fresh, ref $AGAINST_REF@${head_sha:0:12}; silent"
    cp "$STATE_DIR/non-fresh.new" "$STATE_FILE"
    mv "$RESULT_FILE.partial" "$RESULT_FILE"
    exit 0
fi
if [ "$previous_exists" -eq 0 ] && [ -z "$gap_note" ]; then
    # First run has nothing to have changed from. Recording the baseline and
    # saying nothing is right; announcing every path once would be the standing
    # count this check exists to avoid.
    echo "[$(ts)] first run: baseline of $n_now non-fresh recorded; silent"
    cp "$STATE_DIR/non-fresh.new" "$STATE_FILE"
    mv "$RESULT_FILE.partial" "$RESULT_FILE"
    exit 0
fi

# ── build and post the transition ──────────────────────────────────────────
desc=""
if [ -n "$gap_note" ]; then
    desc+="⏱️ **$gap_note**"$'\n\n'
fi
if [ -n "$entered" ]; then
    desc+='⚠️ **No longer matches '"$AGAINST_REF"':**'$'\n'
    while IFS=$'\t' read -r state path; do
        desc+="• \`${path}\` — ${state}"$'\n'
    done <<< "$entered"
fi
if [ -n "$left" ]; then
    [ -n "$desc" ] && desc+=$'\n'
    desc+='✅ **Reconciled:**'$'\n'
    while IFS=$'\t' read -r state path; do
        desc+="• \`${path}\` — was ${state}"$'\n'
    done <<< "$left"
fi
desc+=$'\n''_'"$n_now"' non-fresh in all, against '"$AGAINST_REF"'@'"${head_sha:0:12}"'_'

# A path that fell out of step is "look today", not "wake someone": nothing is
# down, and the file has been wrong for however long it took to notice.
if [ -n "$entered" ] || [ -n "$gap_note" ]; then severity=warn; else severity=recovery; fi
ktp_alert_route "$severity" || die "unknown severity $severity" 2
# A recovery defaults to the page lane, where this producer never posts.
[ "$severity" = recovery ] && KTP_ALERT_LANE="$KTP_LANE_OPS_DAILY"
ktp_alert_channel "$KTP_ALERT_LANE" "$ALERT_CHANNEL" \
    || die "no channel for lane $KTP_ALERT_LANE; map it in /etc/ktp/discord-relay.conf" 2

payload="$(jq -n \
    --arg ch "$KTP_ALERT_CHANNEL" \
    --arg title "${KTP_ALERT_GLYPH} KTP install freshness — $(hostname -s)" \
    --arg desc "$desc" \
    --arg footer "ktp-install-freshness @ $(TZ=America/New_York date '+%Y-%m-%d %H:%M %Z')" \
    --argjson color "$KTP_ALERT_COLOR" \
    '{channelId:$ch, embeds:[{title:$title, description:$desc, color:$color, footer:{text:$footer}}]}')"

http="$(curl -sS -o "$STATE_DIR/relay-response.txt" -w '%{http_code}' \
    -X POST "${RELAY_URL:-}" \
    -H "X-Relay-Auth: ${AUTH_SECRET:-}" \
    -H 'Content-Type: application/json' \
    -d "$payload" 2>&1 || echo 000)"
if [ "$http" != "200" ] && [ "$http" != "204" ]; then
    echo "[$(ts)] WARN: relay returned HTTP $http" >&2
    echo "[$(ts)] transition NOT saved and $RESULT_FILE NOT updated — it will be re-announced on the next run" >&2
    rm -f "$RESULT_FILE.partial"
    exit 3
fi
cp "$STATE_DIR/non-fresh.new" "$STATE_FILE"
mv "$RESULT_FILE.partial" "$RESULT_FILE"
echo "[$(ts)] posted (HTTP $http) severity=$severity lane=$KTP_ALERT_LANE via=$KTP_ALERT_CHANNEL_SOURCE" \
     "entered=$(printf '%s' "$entered" | grep -c . || true) left=$(printf '%s' "$left" | grep -c . || true) total=$n_now"
