#!/bin/bash
# Decide whether this week's fleet audit needs a human -- or the model that
# writes for one. Run by fleet-audit.yml after the collect steps; reads their
# three output files from the working directory and prints GITHUB_OUTPUT lines.
#
# WHY THIS IS A FILE AND NOT A run: BLOCK
# The gate is the thing that keeps the audit from becoming wallpaper. It was a
# 40-line bash block inside YAML, which nothing could test, and its third leg
# was wrong in a way a test would have caught: it treated ktp-restart-drift.py's
# nonzero exit as news. That script reports DIVERGES for as long as the tracked
# .example runs ahead of the fleet -- which is the normal state between a merge
# and a redeploy, and was true on every run. So needs_triage was always true,
# every Monday woke the model, and every triage said "known, no action". That
# is the exact failure ALERT_COVERAGE.md records five times.
#
# WHAT COUNTS AS NEWS
#   1. Repo-vs-fleet drift NEW since last run, per the audit's own delta line.
#   2. A LinuxGSM monitor patch fault, on any run -- this has cost a match
#      window before and does not depend on state.
#   3. A CHANGE in what the restart-drift check reports: a new divergence, a
#      host that dropped off, or a resolution. Not the level -- the change.
#      This is how ktp-data-server-health.sh already treats persistent-down,
#      and it is the estate's settled answer to repeat alerts.
#   4. The restart-drift check failing to complete at all, or missing a host.
#      That is a broken instrument, not drift, and it is always news. See 12.
#   5. A data-server health item open longer than KTP_GATE_LONG_OPEN_DAYS
#      (default 3). The hourly check pages once when an item appears and never
#      again while it persists -- that is correct for a channel and wrong for
#      a week: ktp-identity-reconcile.service sat failed for ten days after its
#      one post. Age, not presence, is the signal, and it nags weekly by design:
#      the triage comments on the one open issue until someone closes it.
#      Age is measured from `fault_since` where the state file has one and from
#      `since` otherwise. They are different facts: the same unit was stamped
#      2026-09-17, the hour the producer started watching, for a fault that
#      began 2026-09-08 -- a 13-day outage this gate would have called four
#      days old. A fault older than its watcher reads as new, and nothing in
#      the two dates being equal says they were ever checked against anything.
#   6. The health check itself not having written for KTP_GATE_HEALTH_STALE_H
#      (default 6) hours. Nothing else watches the watcher.
#   7. A CHANGE in what the distribute-tree check reports, and that check
#      failing to complete. Same transition rule and same reasoning as 3 and 4:
#      the fleet carries long-standing source-vs-instance divergence, and
#      reporting the level every week would make this wallpaper within a month.
#   8. Any per-instance hazard, on every run -- a level, not a transition, and
#      the only one here. A path carrying per-instance data that no
#      excludePatterns declares is armed: one touch of the source overwrites
#      every instance's copy with a single one, within a minute, with nothing
#      reporting it. That does not depend on state, the same argument leg 2
#      makes for the monitor patch, and it nags weekly exactly as leg 5 does --
#      deliberately, because one line in servers.json retires it for good.
#   9. A CHANGE in what the config-KEY check reports. Leg 7 one level down: it
#      names the key rather than the file, which is what the August 2026
#      discord.ini revert needed -- `discord_channel_id_default` was DELETED
#      from the source, and an md5 comparison can only say the file differs.
#  10. Config key drift reaching fewer instances than expected, or not
#      finishing. A level. A partial sweep reported as clean is exactly how
#      that incident stayed invisible for six weeks.
#  11. A config path the key check could not COMPARE, on every run -- a level.
#      Nothing was compared for it, which is not the same as it agreeing. ⚠️ Not
#      the same as "could not parse" either, which is what this leg said until
#      2026-10-28: the commonest cause is a path in the distributor's watch
#      patterns that NO target accepts, which parses fine and is not fixed by a
#      reader. Those are counted out separately so the issue title stops naming
#      a malformed file that does not exist. A path every target names in
#      `excludePatterns` is not counted at all (ruled 2026-11-12): that entry is
#      the declared exception. It stays in the transition baseline, so a path
#      entering or leaving that set is still news once.
#
#  12. A check that COULD NOT LOOK, on every run -- a level. Each collect step
#      writes its check's exit status to <name>.rc, and the fleet standard
#      (scripts/README.md, "Exit codes") is 0 clean, 1 finding, anything else
#      could not look. The status decides; the completion marker each check
#      prints is kept only to cross-check it, and the two disagreeing is itself
#      news. A missing .rc means the check never ran. One deliberate quiet case:
#      the config-key check exits 3, and only 3, when the sole shortfall is the
#      ruled-excluded paths (leg 11). Its 2 always fires, whatever the output
#      says: a required path not compared is a 2, and the ruled path is in the
#      output every week.
#  13. A static page under sites/ that differs from what its public URL serves,
#      on every run -- a level, like leg 8. One copy to the data server retires
#      it, and until then the live page is not the reviewed one. A page that
#      could not be fetched is leg 12's could-not-look.
#
# Inputs (cwd):  audit-stdout.txt  audit-report.md  restart-drift.txt
#                distribute-drift.txt  config-key-drift.txt  static-pages.txt
#                health-state.json  audit.rc  restart-drift.rc
#                distribute-drift.rc  config-key-drift.rc  static-pages.rc
# State:         $KTP_GATE_STATE_DIR/ktp-restart-drift-ci.txt (default /var/lib)
#                $KTP_GATE_STATE_DIR/ktp-distribute-drift-ci.txt
#                $KTP_GATE_STATE_DIR/ktp-config-key-drift-ci.txt
# Output:        needs_triage=true|false and reason=... on stdout, one per line,
#                in GITHUB_OUTPUT form. Exit 0 always; a gate that crashes
#                would skip triage silently, which is the worst outcome here.
#                It is a reporter: its verdict is needs_triage, not its status.

set -uo pipefail

state_dir="${KTP_GATE_STATE_DIR:-/var/lib}"
prev="$state_dir/ktp-restart-drift-ci.txt"
reasons=""

# Leg 12. Sets `looked`: full (a verdict over everything), partial (finished,
# but said it missed something) or none (no usable output). $3 is the check's
# coverage as "got want", empty when its completion marker is absent.
looked=none
status=""
read_status() {
    local label="$1" rc_file="$2" coverage="$3" rc got want
    rc=""
    [ -r "$rc_file" ] && rc="$(tr -d '[:space:]' < "$rc_file")"
    got="${coverage%% *}"
    want="${coverage##* }"
    looked=none
    status="$rc"
    case "$rc" in
        '')
            reasons="${reasons}${label} check did not complete (no exit status recorded). " ;;
        0|1)
            if [ -z "$coverage" ]; then
                reasons="${reasons}${label} check exited ${rc} but printed no completion line -- exit code and output disagree. "
            elif [ "$got" != "$want" ]; then
                looked=partial
                reasons="${reasons}${label} check exited ${rc} but reached only ${got} of ${want} -- exit code and output disagree. "
            else
                looked=full
            fi ;;
        *)
            if [ -z "$coverage" ]; then
                reasons="${reasons}${label} check did not complete (exit ${rc}: it could not look). "
            else
                looked=partial
            fi ;;
    esac
}
coverage_of() {
    grep -Eo "$1 [0-9]+/[0-9]+" "$2" 2>/dev/null | tail -1 \
        | sed -E 's/.* ([0-9]+)\/([0-9]+)$/\1 \2/'
}
# $1 label, $2 what was being reached, $3 coverage as "got want".
partial_reason() {
    local got="${3%% *}" want="${3##* }"
    if [ "$got" = "$want" ]; then
        reasons="${reasons}$1 exited ${status} after reaching ${got}/${want} $2 -- it could not look, and its output says why. "
    else
        reasons="${reasons}$1 could not reach every $2 (${got}/${want} reached). "
    fi
}

before="$reasons"
read_status "Fleet drift audit" audit.rc "$(coverage_of '^hosts reached:' audit-stdout.txt)"
if [ "$looked" = partial ] && [ "$reasons" = "$before" ]; then
    partial_reason "Fleet drift audit" host "$(coverage_of '^hosts reached:' audit-stdout.txt)"
fi

# 1. New repo drift. The audit prints no delta on its very first run against a
#    fresh state file, so this leg is quiet then by construction -- the
#    alternative is triaging every long-standing item at once on run one.
new_count="$(sed -n 's/.*Repo-drift delta vs last run: +\([0-9]\+\) new.*/\1/p' audit-stdout.txt 2>/dev/null | head -1)"
new_count="${new_count:-0}"
if [ "$new_count" -gt 0 ]; then
    reasons="${reasons}${new_count} new repo-drift item(s). "
fi

# 2. Monitor patch. These three states are the ones that kill live servers or
#    leave a monitor that parses nothing and restarts nothing, silently.
if grep -qE 'parse=BROKEN|parse=MISSING|oldtype=armed' audit-report.md 2>/dev/null; then
    reasons="${reasons}LinuxGSM monitor patch fault. "
fi

# 3 and 4. Restart-drift, as a transition. Reduce the report to its stable
#    lines: DRIFT and REPO findings verbatim, UNREACHABLE trimmed to host and exception
#    class -- the redacted detail after it can differ between two identical
#    outages and must not read as a change.
before="$reasons"
read_status "Restart-drift" restart-drift.rc "$(coverage_of '^hosts reached:' restart-drift.txt)"
if [ "$looked" != none ]; then
    if [ "$looked" = partial ] && [ "$reasons" = "$before" ]; then
        partial_reason "Restart-drift check" host "$(coverage_of '^hosts reached:' restart-drift.txt)"
    fi
    cur="$(grep -E '^REPO:|DRIFT:|UNREACHABLE' restart-drift.txt \
           | sed -E 's/(UNREACHABLE \([^)]*\)).*/\1/' | sort || true)"
    if [ -f "$prev" ]; then
        if [ "$cur" != "$(cat "$prev")" ]; then
            reasons="${reasons}Restart-script drift changed since last run. "
        fi
    fi
    # Save the baseline whether or not it changed. The write can fail on a
    # read-only checkout (tests, a dry local run); that must not fail the gate.
    printf '%s\n' "$cur" > "$prev" 2>/dev/null || true
fi

# 7 and 8. Distribute-tree drift. Same transition shape as 3 and 4, plus the one
#    level leg in this file. `targets reached:` is the completion marker: the
#    check prints it on every run that finished, and its absence means the sweep
#    died -- which renders identically to a clean fleet if nobody asks.
before="$reasons"
read_status "Distribute-drift" distribute-drift.rc "$(coverage_of 'targets reached:' distribute-drift.txt)"
if [ "$looked" != none ]; then
    if [ "$looked" = partial ] && [ "$reasons" = "$before" ]; then
        partial_reason "Distribute-drift check" target "$(coverage_of 'targets reached:' distribute-drift.txt)"
    fi
    dist_prev="$state_dir/ktp-distribute-drift-ci.txt"
    dist_cur="$(grep -E '^DRIFT:|^Unreachable:' distribute-drift.txt | sort || true)"
    if [ -f "$dist_prev" ] && [ "$dist_cur" != "$(cat "$dist_prev")" ]; then
        reasons="${reasons}Distribute-tree drift changed since last run. "
    fi
    printf '%s\n' "$dist_cur" > "$dist_prev" 2>/dev/null || true

    # A level, deliberately. Parsed off the check's own summary line rather than
    # counted here, so the gate and the report can never disagree about how many
    # there are.
    hazards="$(sed -n 's/.*per-instance hazards: \([0-9]\+\).*/\1/p' distribute-drift.txt | tail -1)"
    hazards="${hazards:-0}"
    if [ "$hazards" -gt 0 ]; then
        reasons="${reasons}${hazards} distribute path(s) carry undeclared per-instance data. "
    fi
fi

# 9, 10 and 11. Config key drift -- the key-level half of leg 7. The findings are
#    a TRANSITION, for the same reason: the fleet carries long-standing
#    source-vs-instance divergence, and reporting the level weekly would make
#    this wallpaper inside a month. Two LEVELS alongside it, both deliberate:
#      * coverage short of the expected instances, or the check not finishing at
#        all. A sweep that quietly dropped hosts renders identically to a clean
#        fleet, and that is this incident's own failure mode -- the alert that
#        missed it was a count of failures, and it read zero because the code
#        path never ran. `instances compared:` is the completion marker.
#      * a path that could not be COMPARED. That is a question left open, not
#        drift, and it stays open until someone gives the file a reader or the
#        exclusion that silenced it is reconciled. Finite and actionable, so it
#        nags. The one exception is a path every target names in
#        `excludePatterns`: the key check keeps it in scope and prints it, and
#        the count it reports as `ruled-excluded:` is not counted here.
# The status is read without the coverage cross-check: leg 10 below already
# reports short coverage, in its own words, on every run.
key_cov="$(coverage_of 'instances compared:' config-key-drift.txt)"
key_rc=""
[ -r config-key-drift.rc ] && key_rc="$(tr -d '[:space:]' < config-key-drift.rc)"
read_status "Config-key-drift" config-key-drift.rc "${key_cov:+x x}"
if [ "$looked" != none ]; then
    key_before="$reasons"
    key_prev="$state_dir/ktp-config-key-drift-ci.txt"
    # KEYDRIFT-INCONCLUSIVE is in the baseline too, deliberately. Without it,
    # one path gaining a reader while another loses one is byte-identical here
    # and the swap goes unflagged; the count leg below still fires, so the
    # change was never silent, but WHICH path changed was not in the signal.
    key_cur="$(grep -E '^KEYDRIFT:|^KEYDRIFT-INCONCLUSIVE:|^KEYDRIFT-UNREACHABLE:' config-key-drift.txt | sort || true)"
    if [ -f "$key_prev" ] && [ "$key_cur" != "$(cat "$key_prev")" ]; then
        reasons="${reasons}Config key drift changed since last run. "
    fi
    printf '%s\n' "$key_cur" > "$key_prev" 2>/dev/null || true

    # Both parsed off the check's own headline rather than recounted here, so
    # the gate and the report can never disagree about the numbers.
    coverage="$(sed -n 's/.*instances compared: \([0-9]\+\)\/\([0-9]\+\).*/\1 \2/p' config-key-drift.txt | tail -1)"
    if [ -n "$coverage" ]; then
        got="${coverage%% *}"
        want="${coverage##* }"
        if [ "$got" != "$want" ]; then
            reasons="${reasons}Config key drift reached only ${got} of ${want} instances -- a partial sweep, not a clean fleet. "
        fi
    fi
    key_uncompared="$(sed -n 's/.*inconclusive: \([0-9]\+\).*/\1/p' config-key-drift.txt | tail -1)"
    key_uncompared="${key_uncompared:-0}"
    # A SUBSET of the above, not a second group. Absent from an older artifact,
    # which is why it defaults to 0 rather than failing the leg.
    key_excluded="$(sed -n 's/.*excluded-everywhere: \([0-9]\+\).*/\1/p' config-key-drift.txt | tail -1)"
    key_excluded="${key_excluded:-0}"
    # A subset of THAT: paths servers.json excludes by name on every target, the
    # declared exception (ruled 2026-11-12). The only count subtracted. A value
    # that is not a subset is ignored, so a malformed headline fires rather than
    # silencing the leg.
    key_ruled="$(sed -n 's/.*ruled-excluded: \([0-9]\+\).*/\1/p' config-key-drift.txt | tail -1)"
    key_ruled="${key_ruled:-0}"
    if [ "$key_ruled" -gt "$key_excluded" ]; then
        key_ruled=0
    fi
    key_open=$((key_uncompared - key_ruled))
    if [ "$key_open" -gt 0 ]; then
        reasons="${reasons}${key_open} config path(s) could not be compared, so nothing was checked for them. "
        if [ $((key_excluded - key_ruled)) -gt 0 ]; then
            reasons="${reasons}$((key_excluded - key_ruled)) of those parse fine and are accepted by no target. "
        fi
    fi
    # Could not look, and neither level leg above said at what. A transition
    # reason does not count: it is gone next week.
    key_said=0
    case "${reasons#"$key_before"}" in
        *"reached only"*|*"could not be compared"*) key_said=1 ;;
    esac
    # Quiet on the check's own code for "ruled-excluded paths only", and only
    # while the output backs it. The ruled path is present every week, so the
    # text alone would also silence a required path that was never compared.
    key_quiet=0
    if [ "$key_rc" = 3 ] && [ "$key_ruled" -gt 0 ] && [ "$key_open" -eq 0 ] \
       && ! grep -qE '^KEYDRIFT-UNREACHABLE:|^KEYDRIFT:|CHECK DID NOT RUN' config-key-drift.txt; then
        key_quiet=1
    fi
    if [ "$key_rc" != 0 ] && [ "$key_rc" != 1 ] && [ "$key_said" -eq 0 ] && [ "$key_quiet" -eq 0 ]; then
        reasons="${reasons}Config-key-drift check could not look (exit ${key_rc}); see its CHECK DID NOT RUN line. "
    fi
fi

# 13. Static page drift, a level. Counted off the check's own DRIFT lines, the
#     ones it prints only for a page it fetched and compared.
before="$reasons"
static_cov="$(coverage_of '^pages reached:' static-pages.txt)"
read_status "Static-page" static-pages.rc "$static_cov"
if [ "$looked" != none ]; then
    if [ "$looked" = partial ] && [ "$reasons" = "$before" ]; then
        partial_reason "Static-page check" page "$static_cov"
    fi
    static_drift="$(grep -c '^DRIFT ' static-pages.txt 2>/dev/null || true)"
    static_drift="${static_drift:-0}"
    if [ "$static_drift" -gt 0 ]; then
        reasons="${reasons}${static_drift} static page(s) differ from their tracked copy. "
    fi
fi

# 5 and 6. Long-open health items, and a health check that stopped writing.
#    python3 rather than jq: the runner and every test host have it, and the
#    audit this gate serves is python3 already.
# The first interpreter that actually runs: a Windows workstation's `python3`
# can be a Store stub that prints an install hint and exits 9009, and `|| true`
# below would read that as "nothing to say".
py=python3
for cand in python3 python; do
    if "$cand" -c pass >/dev/null 2>&1; then py=$cand; break; fi
done
health_reason="$("$py" - "${KTP_GATE_LONG_OPEN_DAYS:-3}" "${KTP_GATE_HEALTH_STALE_H:-6}" <<'PY' 2>/dev/null || true
import json, sys, time
from datetime import datetime
days, stale_h = float(sys.argv[1]), float(sys.argv[2])
# Every run, not once: this leg watches the watcher, and a watcher whose state
# cannot be read is blind for as long as that lasts.
try:
    doc = json.load(open("health-state.json", encoding="utf-8"))
except FileNotFoundError:
    print("Health state file is missing; the health check's state could not be read. ")
    sys.exit(0)
except Exception:
    print("Health state file is unreadable or empty; the health check's state could not be read. ")
    sys.exit(0)
if not isinstance(doc, dict) or not doc:
    print("Health state file is empty; the health check's state could not be read. ")
    sys.exit(0)
fmt = "%Y-%m-%d %H:%M:%S"
now = time.time()
try:
    updated = datetime.strptime(str(doc.get("updated_at", "")), fmt).timestamp()
except ValueError:
    print("Health state has no readable updated_at; cannot tell whether the health check is writing. ")
    sys.exit(0)
if now - updated > stale_h * 3600:
    print("Health check has not written for %dh. " % ((now - updated) // 3600))
    sys.exit(0)
def stamp(value):
    try:
        return datetime.strptime(value, fmt).timestamp()
    except (TypeError, ValueError):
        return None

# `since` is when the health check first SAW the item, not when the fault
# started, so an age taken from it under-counts anything older than the producer
# watching it -- and under-counting is the direction that keeps a fault below
# this gate indefinitely. `fault_since` carries an onset wherever a durable
# signal knows one. It is sparse, and its absence means "no better answer",
# never "no fault", so the fallback stays `since` and this leg cannot go quiet
# for want of the new field.
faults = doc.get("fault_since") or {}
old = []
for key, since in (doc.get("since") or {}).items():
    detected = stamp(since)
    if detected is None:
        continue
    onset = min(t for t in (detected, stamp(faults.get(key))) if t is not None)
    age = (now - onset) / 86400
    if age < days:
        continue
    seen = (now - detected) / 86400
    # Both numbers whenever they disagree: the age is what decides, and the
    # detection date is what explains why nobody had been told.
    if int(age) != int(seen):
        old.append("%s (%dd, first seen %dd ago)" % (key, age, seen))
    else:
        old.append("%s (%dd)" % (key, age))
if old:
    print("%d health item(s) open over %gd: %s. " % (len(old), days, ", ".join(sorted(old))))
PY
)"
if [ -n "$health_reason" ]; then
    reasons="${reasons}${health_reason}"
fi

if [ -n "$reasons" ]; then
    echo "needs_triage=true"
else
    echo "needs_triage=false"
    reasons="Nothing new."
fi
echo "reason=$reasons"
