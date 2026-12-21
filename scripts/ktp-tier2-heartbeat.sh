#!/usr/bin/env bash
# ktp-tier2-heartbeat — alert if the Tier 2 integration suite has gone quiet.
#
# Tier 2 runs nightly (schedule) + on integration-test PRs, on a self-hosted
# runner. If the runner dies or the schedule breaks, the suite silently stops —
# and "no signal" looks identical to "all green". This watches the last-run
# markers the workflow writes (tier2-integration.yml "Record Tier 2 last-run
# marker" step) and alerts to Discord on a state transition. The watcher must
# NOT share fate with the watched, so this runs as a plain data-server cron, not
# on the GH runner.
#
# TWO markers, watched independently and reported BY NAME:
#   - tier2-last-run.json          (the `main` leg — what the fleet runs)
#   - tier2-last-run-preprod.json  (the `preprod` leg — what staging exercises)
# The workflow's nightly schedule writes both (matrix.target_ref: preprod +
# main), but PR-triggered runs only ever stamp the leg they targeted. Watching
# only one of the two is the exact blind spot this script used to have: it
# watched `tier2-last-run.json` alone, so a false alarm fired claiming the
# runner was offline/broken (65h "since last run") while the runner was
# active/running with 0 restarts and had completed a `preprod` job 35 minutes
# earlier — that run simply never touched the marker this script was reading.
# Fix is structural, not a wider threshold: check both, name both in every
# alert, and let either one going stale be visible as *which one*. Do not
# collapse this back to "either marker is fine" — that reintroduces the same
# blind spot with different marker.
#
# Open question this does NOT resolve: whether `preprod` is a permanent lane
# or folds back into `main` after the pending ABI wave activates. This design
# does not need to know. If preprod stays permanent, both checks keep firing
# forever and that's correct. If preprod is retired, its nightly leg stops
# being scheduled, its marker goes stale, and — left alone — this script would
# alert on that forever, which is now a false alarm about a lane nobody is
# running. preprod is now retired in this repo, so the leg is OFF BY DEFAULT and
# the cron file's KTP_TIER2_WATCH_PREPROD=0 merely agrees. The default used to be
# 1, and since cron env lines reach only the job cron launches, every hand run
# re-engaged the dead leg and reported its frozen marker as a lane that had
# stopped. Set KTP_TIER2_WATCH_PREPROD=1 if a second lane is ever revived; don't
# repoint KTP_TIER2_MARKER_PREPROD at the main marker instead, that silently makes
# both checks watch the same file, which has the same blind spot as one marker.
#
# Also watches for runner stack drift vs the fleet (ktp-tier2-stack-drift.py):
# a stale module stack makes green runs certify an environment that exists
# nowhere — caught drifted 06-28→07-10 (.926 engine, never-shipped dev dodx).
#
# And counts Runner.Listener processes. `systemctl restart` only reaches the
# unit's cgroup, so a listener that has been re-parented to PID 1 survives it
# and answers jobs alongside the new one. On 2026-09-03 that raced two workers
# onto one job: the systemd one lost on a shared _diag/pages file and exited
# 102 in two seconds, and every visible symptom pointed elsewhere — the job log
# ended in `Failed to CreateArtifact: (403) Forbidden` (the token had been
# invalidated by the duplicate worker) and the suite step read "The operation
# was canceled", so the innocent PR under it looked like the cause. Nothing
# about a second listener is visible from the unit's status, the job log, or
# the run markers above; the count is the only honest signal, and PPID 1 is the
# tell that names which one is the orphan.
#
# Mirrors scripts/ktp-data-server-health.sh: state-file so we alert on
# transitions only (no chat spam while persistently down), relay creds from
# /etc/ktp/discord-relay.conf.
#
# And, per tier-2 runner (KTP_TIER2_RUNNERS), its systemd unit state and how
# long since it last started a job. Two runners share one label and one run
# marker, so the marker stays fresh while either of them works; only a
# per-runner check sees the other one die. A runner marked optional is skipped
# until it is registered, so declaring the second one ahead of its install does
# not page.
#
# Install (on the data server):
#   sudo cp scripts/ktp-tier2-heartbeat.sh /usr/local/bin/
#   sudo cp scripts/ktp-tier2-stack-drift.py /usr/local/bin/
#   sudo cp scripts/ktp-tier2-heartbeat.cron /etc/cron.d/ktp-tier2-heartbeat
set -euo pipefail

CONFIG="${KTP_RELAY_CONFIG:-/etc/ktp/discord-relay.conf}"
MARKER="${KTP_TIER2_MARKER:-/opt/ktp-tier2-runner/tier2-last-run.json}"
WATCH_PREPROD="${KTP_TIER2_WATCH_PREPROD:-0}"
MARKER_PREPROD="${KTP_TIER2_MARKER_PREPROD:-$(dirname "$MARKER")/tier2-last-run-preprod.json}"
STATE="${KTP_TIER2_HEARTBEAT_STATE:-/var/lib/ktp-tier2-heartbeat.state}"
# Every tier-2 runner on this box, as `name:dir[:optional]`. They share one
# label, so GitHub hands a job to whichever is idle and the run marker below
# cannot say which runner is dead; each one is watched on its own. An optional
# runner is watched only once its `.runner` file exists, so declaring one before
# it is installed costs nothing.
RUNNERS="${KTP_TIER2_RUNNERS:-ktp-tier2-neindataatl:/opt/ktp-tier2-runner/actions-runner ktp-tier2-neindataatl-2:/opt/ktp-tier2-runner/actions-runner-2:optional}"
UNIT_PREFIX="${KTP_TIER2_UNIT_PREFIX:-actions.runner.afraznein-KTPInfrastructure.}"
WATCH_SERVICE="${KTP_TIER2_WATCH_SERVICE:-1}"
WATCH_RUNNER_JOBS="${KTP_TIER2_WATCH_RUNNER_JOBS:-1}"
# Per runner, not per suite: with two runners on one queue a quiet day can leave
# one of them idle for longer than the marker's window without anything wrong.
RUNNER_MAX_AGE_SECONDS="${KTP_TIER2_RUNNER_MAX_AGE:-259200}"
# Counts each runner's own listener by its full path, so other runners
# registered on this box (ops, install) are not read as duplicates of it. The
# assertion is "the number we expect", not "at most one". The two overrides
# below apply to the FIRST runner only; every other runner expects one.
WATCH_LISTENERS="${KTP_TIER2_WATCH_LISTENERS:-1}"
EXPECTED_LISTENERS="${KTP_TIER2_EXPECTED_LISTENERS:-1}"
LISTENER_PATTERN="${KTP_TIER2_LISTENER_PATTERN:-}"
# 36h: nightly cadence (24h) + a full skipped day of margin before we cry wolf.
MAX_AGE_SECONDS="${KTP_TIER2_MAX_AGE:-129600}"
MAX_AGE_SECONDS_PREPROD="${KTP_TIER2_MAX_AGE_PREPROD:-$MAX_AGE_SECONDS}"
# Default to the shared scheduled-report channel (perf-rollup / canary / tier2
# embeds). Override with TIER2_REPORT_CHANNEL in the relay conf.
CHANNEL_DEFAULT="1498813261263405097"

# A check that persists its own verdict cannot be exercised by hand: a run under
# a different environment measures a different program and then saves the answer
# where the alerter reads it. So writing is opt-in, and cron is the only thing
# that opts in on its own.
#
# The environment is the whole hazard here, not an edge case. Cron env lines reach
# only the job cron itself launches, so every switch set there is back at its
# default in a shell run, and the verdict a different environment produces is
# what would get saved. The alerter keys on
# TRANSITIONS, so that lands either as a spurious page or, worse, as a stored
# state the next genuine change reads back as a return to normal.
under_cron() {
    # Not a tty test: ssh pipes, systemd-run and CI have no tty either, so that
    # would hand the write straight back to the runs this is guarding.
    # A fallback, not the arming mechanism: cron execs through SHELL, so a bash
    # that forks instead of exec-ing makes $PPID's comm `bash` and the scheduled
    # run silently stops writing — and the tests stub `ps`, so none of them sees
    # the real parent. Install the cron file; its WRITE=1 is the measured path.
    local pcomm
    pcomm="$(ps -o comm= -p "${PPID:-0}" 2>/dev/null | head -1 | tr -d ' ' || true)"
    case "$pcomm" in cron|crond|CRON) return 0 ;; esac
    return 1
}
# Set to 1 by the cron file; the parent check covers a deployed cron file that
# predates that line, so arming does not wait on a re-install.
WRITE_STATE="${KTP_TIER2_HEARTBEAT_WRITE:-}"
case "${1:-}" in
    ""|--cron) ;;
    # Not a read-only probe: the drift leg below runs either way and writes its
    # own state file. This suppresses the post and THIS script's state, no more.
    --dry-run) WRITE_STATE=0 ;;
    --write)   WRITE_STATE=1 ;;
    *) echo "usage: ${0##*/} [--dry-run|--write]" >&2; exit 64 ;;
esac
if [ -z "$WRITE_STATE" ]; then
    if under_cron; then WRITE_STATE=1; else WRITE_STATE=0; fi
fi
[ "$WRITE_STATE" = "1" ] || echo "tier2-heartbeat: DRY RUN — nothing is posted and the state file is not touched (pass --write to arm it)"

# Relay creds (KEY="value" lines). Same file the workflow embed step reads.
# `if`, not `[ -f x ] && .`: with `set -e` a missing conf made the watcher exit
# 1 before it checked anything, so the one thing that reports silence would
# itself have gone silent. The no-creds path below is the intended behaviour.
# shellcheck disable=SC1090
if [ -f "$CONFIG" ]; then . "$CONFIG"; fi
RELAY_URL="${RELAY_URL:-}"
AUTH_SECRET="${AUTH_SECRET:-}"
CHANNEL="${TIER2_REPORT_CHANNEL:-$CHANNEL_DEFAULT}"

now="$(date +%s)"

# "0" or a decimal with no leading zero, short enough not to overflow.
is_epoch() {
    case "$1" in
        0) return 0 ;;
        ''|0*|*[!0-9]*) return 1 ;;
    esac
    [ "${#1}" -le 12 ]
}

# ── Determine one marker's health state — called once per leg ───────────────
# Emits "<state>\x1f<detail>" on stdout; state is one of ok/stale/failed.
check_marker() {
    local path="$1" label="$2" max_age="$3"
    local m_state="ok" m_detail m_ts m_outcome m_run_id m_age
    if [ ! -f "$path" ]; then
        m_state="stale"
        m_detail="$label: no run marker at \`$path\` — has this leg ever run on this runner?"
    else
        m_ts="$(jq -r '.ts // 0' "$path" 2>/dev/null || echo 0)"
        m_outcome="$(jq -r '.outcome // "unknown"' "$path" 2>/dev/null || echo unknown)"
        m_run_id="$(jq -r '.run_id // "?"' "$path" 2>/dev/null || echo '?')"
        # Validate before any arithmetic: bash evaluates a string operand as an
        # expression, so a subscript like x[$(cmd)] in the runner-writable marker
        # runs cmd as root. A leading zero would also parse as octal.
        if ! is_epoch "$m_ts"; then
            m_state="stale"
            m_detail="$label: run marker at \`$path\` has an invalid \`ts\` (not a plain integer) — treating the leg as not running."
            printf '%s\x1f%s\n' "$m_state" "$m_detail"
            return 0
        fi
        m_age=$(( now - m_ts ))
        if [ "$m_ts" -eq 0 ] || [ "$m_age" -gt "$max_age" ]; then
            m_state="stale"
            m_detail="$label: last run $((m_age / 3600))h ago (threshold $((max_age / 3600))h) — offline or schedule broken?"
        elif [ "$m_outcome" != "success" ]; then
            # Anything that is not an explicit success is unhealthy. This used to
            # test `= "failure"`, which let every OTHER non-success outcome read
            # as green: on 2026-08-09 and 08-10 the suite wedged in teardown,
            # GitHub killed the job at its 30m ceiling, the workflow recorded
            # outcome="cancelled" — and this heartbeat reported ok both mornings
            # while the suite had not completed once. An allowlist is the only
            # shape that cannot be widened by a new outcome string upstream.
            m_state="failed"
            m_detail="$label: last run (\`$m_run_id\`) did not succeed (outcome: \`$m_outcome\`), $((m_age / 3600))h ago."
        else
            m_detail="$label: healthy — last run $((m_age / 3600))h ago."
        fi
    fi
    printf '%s\x1f%s\n' "$m_state" "$m_detail"
}

main_result="$(check_marker "$MARKER" "main" "$MAX_AGE_SECONDS")"
main_state="${main_result%%$'\x1f'*}"
main_detail="${main_result#*$'\x1f'}"

if [ "$WATCH_PREPROD" = "1" ]; then
    preprod_result="$(check_marker "$MARKER_PREPROD" "preprod" "$MAX_AGE_SECONDS_PREPROD")"
    preprod_state="${preprod_result%%$'\x1f'*}"
    preprod_detail="${preprod_result#*$'\x1f'}"
else
    preprod_state="ok"
    preprod_detail="preprod: not watched (retired; KTP_TIER2_WATCH_PREPROD=1 re-enables it)"
fi

# Worst-of drives the headline bucket; both lines always ride in the body
# regardless of which one is worse — that's the point of watching two.
rank() { case "$1" in failed) echo 2 ;; stale) echo 1 ;; *) echo 0 ;; esac; }
if [ "$(rank "$main_state")" -ge "$(rank "$preprod_state")" ]; then
    state="$main_state"
else
    state="$preprod_state"
fi
detail="$main_detail"$'\n'"$preprod_detail"

# ── Stack-drift check — runs whatever the last run did ───────────────────────
# The runner's module stack must track the fleet (tier2-runner-architecture);
# this makes drift loud instead of checklist-enforced. Deliberate leads (runner
# ahead of fleet as a pre-activation gate) alert once and self-recover after
# the fleet activates. Checker exit 2 = couldn't check (transient SSH etc.) —
# log only, never flap the state.
#
# This used to be gated on `state = ok`, which meant a red Tier 2 switched the
# wave tripwire off: the suite went red 2026-08-04 and the drift check did not
# run again for four days, with a .930 engine staged the whole time. One check
# quietly disarming another is the failure mode to design against, so the two
# are now independent — a failing run still outranks drift for the headline,
# but drift is always measured and always carried in the body.
DRIFT_CHECKER="${KTP_TIER2_DRIFT_CHECKER:-/usr/local/bin/ktp-tier2-stack-drift.py}"
AGG_ENV="${KTP_AGGREGATOR_ENV:-/opt/ktp-profile-aggregator/.env}"
AGG_PY="${KTP_AGGREGATOR_PY:-/opt/ktp-profile-aggregator/venv/bin/python}"
drifted=0
# Outside any WRITE_STATE test on purpose -- see above. The checker takes no
# flags, so --dry-run cannot reach it: it writes its drift-age state file here
# whatever this script was asked to do, including clearing it when nothing drifts.
if [ -x "$AGG_PY" ] && [ -f "$DRIFT_CHECKER" ]; then
    # shellcheck disable=SC1090
    drift_out="$(set -a; . "$AGG_ENV" 2>/dev/null; set +a; "$AGG_PY" "$DRIFT_CHECKER" 2>&1)" && drift_rc=0 || drift_rc=$?
    if [ "$drift_rc" -eq 1 ]; then
        drifted=1
        drift_note="$drift_out — re-sync the runner stack from the fleet (or dismiss if the runner is deliberately leading a staged wave)."
        if [ "$state" = "ok" ]; then
            state="drift"
            detail="$detail"$'\n\n'"$drift_note"
        else
            detail="$detail"$'\n\n'"⚠️ **Stack drift too:** $drift_note"
        fi
    elif [ "$drift_rc" -ge 2 ]; then
        echo "tier2-heartbeat: drift check inconclusive (rc=$drift_rc): $drift_out"
    fi
fi

# ── Per-runner checks: listener count, service state, last job ──────────────
# Listener count is the double-dispatch tripwire. Both directions are faults,
# and neither is visible upstream: MORE than expected means two workers are
# racing the same job (and the loser's failure gets blamed on whatever PR it was
# carrying), FEWER means the runner is not listening at all — which the marker
# checks above only notice 36h later.
#
# A listener count overrides the headline rather than joining the body, because
# a duplicate listener MANUFACTURES the failures the other checks report:
# reading "a leg failed" first sends you to bisect a PR that was never at fault.
#
# The service and last-job checks exist because the marker is shared: a second
# runner can die and the marker stays fresh on the first one's runs.
count_listeners() {  # $1 = pattern; sets lst_n and lst_ps
    # pgrep cannot print the PPID column that names an orphan.
    # shellcheck disable=SC2009
    lst_ps="$(ps -eo pid,ppid,args 2>/dev/null | grep -F "$1" | grep -v grep || true)"
    if [ -z "$lst_ps" ]; then lst_n=0; else lst_n="$(printf '%s\n' "$lst_ps" | wc -l | tr -d ' ')"; fi
}
# Newest per-job worker log; the runner writes one at the start of every job it
# takes. A runner that has never taken one is dated from its registration.
last_job_epoch() {  # $1 = runner dir
    local newest
    # shellcheck disable=SC2012
    newest="$(ls -t "$1"/_diag/Worker_*.log 2>/dev/null | head -1 || true)"
    [ -n "$newest" ] || newest="$1/.runner"
    stat -c %Y "$newest" 2>/dev/null || echo 0
}

listener_state="ok"
listener_detail="listeners: not watched (KTP_TIER2_WATCH_LISTENERS=0)"
listener_key=""
runner_down=""
runner_idle=""
runner_key=""
runner_detail=""
first=1
for entry in $RUNNERS; do
    r_name="${entry%%:*}"; rest="${entry#*:}"
    r_dir="${rest%%:*}"
    r_opt=0; [ "$rest" != "$r_dir" ] && [ "${rest#*:}" = "optional" ] && r_opt=1
    r_label="runner \`$r_name\`"
    if [ "$r_opt" = "1" ] && [ ! -e "$r_dir/.runner" ]; then
        runner_detail="$runner_detail"$'\n'"$r_label: not installed (optional) — not watched."
        first=0; continue
    fi
    r_problems=""
    r_line=""

    if [ "$WATCH_LISTENERS" = "1" ]; then
        if [ "$first" = "1" ]; then
            r_pat="${LISTENER_PATTERN:-$r_dir/bin/Runner.Listener}"; r_exp="$EXPECTED_LISTENERS"; r_pfx=""
        else
            r_pat="$r_dir/bin/Runner.Listener"; r_exp=1; r_pfx="$r_label "
        fi
        count_listeners "$r_pat"
        if [ "$lst_n" -eq "$r_exp" ]; then
            l_line="${r_pfx}listeners: $lst_n (expected $r_exp)."
        elif [ "$lst_n" -gt "$r_exp" ]; then
            listener_state="duplicate"
            l_line="${r_pfx}listeners: **$lst_n** running, expected $r_exp — two workers can answer the same job."$'\n'"A \`PPID 1\` line below is a re-parented orphan that outlived a \`systemctl restart\`; kill that pid, then restart the unit."$'\n'"\`\`\`"$'\n'"$lst_ps"$'\n'"\`\`\`"
        else
            # Duplicate elsewhere outranks absence here: it is the louder cause.
            [ "$listener_state" = "duplicate" ] || listener_state="absent"
            l_line="${r_pfx}listeners: **$lst_n** running, expected $r_exp — nothing is listening for jobs."
        fi
        # The first runner's count keeps its historical key so an upgrade alone
        # does not read as a transition.
        if [ "$first" = "1" ]; then
            listener_key=",listeners=$lst_n"
        elif [ "$lst_n" -ne "$r_exp" ]; then
            r_problems="$r_problems;listeners=$lst_n"
        fi
        if [ "$first" = "1" ]; then listener_detail="$l_line"; else r_line="$r_line"$'\n'"$l_line"; fi
    fi

    if [ "$WATCH_SERVICE" = "1" ]; then
        r_unit="${UNIT_PREFIX}${r_name}.service"
        # svc.sh records the unit it installed; trust that over the naming rule.
        if [ -s "$r_dir/.service" ]; then r_unit="$(head -1 "$r_dir/.service" | tr -d '[:space:]')"; fi
        r_active="$(systemctl is-active "$r_unit" 2>/dev/null | head -1 || true)"
        [ -n "$r_active" ] || r_active="unknown"
        if [ "$r_active" = "active" ]; then
            r_line="$r_line"$'\n'"$r_label: service active."
        else
            runner_down="$runner_down $r_name"
            r_problems="$r_problems;svc=$r_active"
            r_line="$r_line"$'\n'"$r_label: service \`$r_unit\` is **$r_active** — this runner takes no jobs."
        fi
    fi

    if [ "$WATCH_RUNNER_JOBS" = "1" ]; then
        r_last="$(last_job_epoch "$r_dir")"
        is_epoch "$r_last" || r_last=0
        r_age=$(( now - r_last ))
        if [ "$r_last" -eq 0 ]; then
            runner_idle="$runner_idle $r_name"
            r_problems="$r_problems;jobs=none"
            r_line="$r_line"$'\n'"$r_label: no job log and no \`.runner\` under \`$r_dir\` — is this the runner's directory?"
        elif [ "$r_age" -gt "$RUNNER_MAX_AGE_SECONDS" ]; then
            runner_idle="$runner_idle $r_name"
            r_problems="$r_problems;jobs=stale"
            r_line="$r_line"$'\n'"$r_label: last job started $((r_age / 3600))h ago (threshold $((RUNNER_MAX_AGE_SECONDS / 3600))h) — the other runner may be taking all of them."
        else
            r_line="$r_line"$'\n'"$r_label: last job started $((r_age / 3600))h ago."
        fi
    fi

    [ -z "$r_problems" ] || runner_key="$runner_key,$r_name[${r_problems#;}]"
    runner_detail="$runner_detail$r_line"
    first=0
done
detail="$listener_detail$runner_detail"$'\n'"$detail"
if [ "$listener_state" != "ok" ]; then
    state="listeners"
elif [ -n "$runner_down" ]; then
    # A stopped service is why a marker goes stale, so it leads.
    state="runner_down"
elif [ -n "$runner_idle" ] && { [ "$state" = "ok" ] || [ "$state" = "drift" ]; }; then
    state="runner_idle"
fi

# State-file key names EVERY input that can change independently: main marker
# state, preprod marker state, drift flag. A single combined "state" bucket
# would hide a change that doesn't move the bucket — e.g. main flips ok->stale
# while preprod is already stale: the worst-of `state` stays "stale" and a
# key built from that alone would never re-alert on the new information. Same
# class of bug the drift check below already had to be pulled out of.
key="main=$main_state,preprod=$preprod_state"
[ "$drifted" = "1" ] && key="$key,drift=1"
key="$key$listener_key$runner_key"

# State file is "<key>|<epoch of last alert>". Older files hold a bare
# single-value state (pre-two-marker); those never match the new key format,
# so the first run after this upgrade re-alerts if we are currently down —
# same "treat unrecognized as never-alerted" precedent as before.
raw="$(cat "$STATE" 2>/dev/null || echo "")"
prev="${raw%%|*}"
prev_alert="${raw#*|}"
case "$prev_alert" in (*[!0-9]*|"") prev_alert=0 ;; esac
now="$(date +%s)"

# Transition-only alerting meant a persistent outage was announced exactly once.
# The runner was dead 126h; the alert fired correctly on day one, during LAN
# week, and was never repeated — so it read as background chatter and was missed.
# Re-alert on a slow cadence while still down. `ok` is excluded: there is nothing
# to nag about once recovered.
REALERT_SECONDS="${KTP_TIER2_REALERT_SECONDS:-86400}"
repeat=0
if [ "$key" = "$prev" ]; then
    if [ "$state" = "ok" ]; then
        echo "tier2-heartbeat: state=ok (unchanged) — no alert"
        exit 0
    fi
    if [ "$((now - prev_alert))" -lt "$REALERT_SECONDS" ]; then
        echo "tier2-heartbeat: state=$key (unchanged, last alert $(( (now - prev_alert) / 3600 ))h ago) — no alert"
        exit 0
    fi
    repeat=1
fi

# ── Build + post the transition embed ────────────────────────────────────────
case "$state" in
    ok)     title="✅ KTP Tier 2 — recovered"; desc="Tier 2 integration suite healthy (running + stack in sync)."$'\n\n'"$detail"; color=5763719 ;;
    failed) title="❌ KTP Tier 2 — a leg failed"; desc="$detail"; color=15548997 ;;
    # Leads the embed even over a failed leg: a second listener is the cause a
    # failed leg is the symptom of, and the job log blames the innocent PR.
    listeners)
            if [ "$listener_state" = "duplicate" ]; then
                title="🚨 KTP Tier 2 — DUPLICATE runner listener"
            else
                title="🚨 KTP Tier 2 — no runner listener"
            fi
            desc="$detail"; color=15548997 ;;
    runner_down)
            title="🚨 KTP Tier 2 — runner service down:${runner_down}"
            desc="$detail"; color=15548997 ;;
    runner_idle)
            title="⚠️ KTP Tier 2 — runner has not taken a job:${runner_idle}"
            desc="$detail"; color=16763904 ;;
    # Say the suite passed. `drift` is only reachable from state=ok, so this is
    # always true here — and after a red spell the state goes failed → drift
    # without passing through ok, so nothing else ever announces the recovery.
    drift)  title="⚠️ KTP Tier 2 — runner stack drifted from fleet"
            desc="**Both legs ran and passed** — this is about the runner's binaries, not the tests."$'\n\n'"$detail"
            color=16763904 ;;
    *)      title="⚠️ KTP Tier 2 — a leg is not running"; desc="$detail"; color=16763904 ;;
esac
if [ "$repeat" = "1" ]; then
    title="$title — STILL DOWN"
    if [ "$prev_alert" -eq 0 ]; then
        # legacy bare state file: there is no alert timestamp to subtract from,
        # and "496151h ago" (epoch 0) is worse than saying we don't know
        note="Still in this state. No previous alert on record — this watcher was upgraded since the last one."
    else
        note="Still in this state; last alerted $(( (now - prev_alert) / 3600 ))h ago. This is a repeat, not a new failure."
    fi
    desc="$desc"$'\n\n'"$note"
fi
footer="ktp-tier2-heartbeat @ $(TZ=America/New_York date '+%Y-%m-%d %H:%M %Z')"

if [ "$WRITE_STATE" != "1" ]; then
    printf 'tier2-heartbeat: DRY RUN verdict — state file NOT written, relay NOT posted\n'
    printf '  state file : %s\n  stored key : %s\n  this run   : %s\n' \
        "$STATE" "${prev:-<none>}" "$key"
    printf '  would post : %s\n%s\n' "$title" "$desc"
    exit 0
fi

if [ -z "$RELAY_URL" ] || [ -z "$AUTH_SECRET" ]; then
    echo "tier2-heartbeat: relay creds missing in $CONFIG — would have alerted: $title — $desc" >&2
    exit 0
fi

payload="$(jq -n \
    --arg ch "$CHANNEL" --arg title "$title" --arg desc "$desc" \
    --argjson color "$color" --arg footer "$footer" \
    '{channelId: $ch, embeds: [{title: $title, description: $desc, color: $color, footer: {text: $footer}}]}')"

http="$(curl -sS -o /tmp/ktp-tier2-heartbeat-resp.txt -w '%{http_code}' \
    -X POST "$RELAY_URL" \
    -H "X-Relay-Auth: $AUTH_SECRET" \
    -H "Content-Type: application/json" \
    -d "$payload" 2>&1 || echo "000")"

# Consume the edge only once the alert is actually out. Stamping before the
# post — which is what the old code did, despite its comment saying otherwise —
# meant a relay blip silently ate the transition, and a dropped `ok` is gone for
# good because recovery never re-alerts. A persistent relay outage re-posting
# every cycle is the correct louder failure.
case "$http" in
    2*) echo "$key|$now" > "$STATE" 2>/dev/null || true ;;
    *)  echo "tier2-heartbeat: relay POST failed (HTTP $http) — state file NOT advanced, will retry" >&2 ;;
esac
echo "tier2-heartbeat: state $prev -> $key, relay HTTP $http"
