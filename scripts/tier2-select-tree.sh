#!/usr/bin/env bash
# Pick the serverfiles tree this Tier 2 job runs in, so two runners on one box
# never share one. A shared tree is not survivable: the suite rewrites
# discord.ini, ac.ini, ktp_file.ini and reservations.ini in place and tails the
# newest L*.log and witness.jsonl, so a second job reads the first one's logs.
#
# With nothing configured this resolves to $KTP_HLDS_SERVERFILES unchanged and
# writes nothing: the one-runner setup behaves exactly as before.
#
# Runner-side configuration, from the runner's own .env (not the workflow,
# whose job-level env would override a same-named variable):
#   KTP_TIER2_RUNNER_SERVERFILES  this runner's tree
#   KTP_TIER2_MIRROR_FROM         canonical tree to refresh it from each run
# and a `.tier2-runner` file in each tree naming the runner that owns it.
#
# Usage: tier2-select-tree.sh            (in the workflow; needs RUNNER_NAME)
#        tier2-select-tree.sh --excludes (print the mirror exclude list)
set -euo pipefail

# Paths a run writes or restores, plus the artifacts the workflow rebuilds
# every run. Copying them mid-run would hand this tree the other runner's
# transient state, which the fixtures here would then back up as "original".
# Rsync never deletes an excluded path on the receiver, so they stay this tree's own.
EXCLUDES=(
    /.tier2-runner
    /*.log
    /dod/logs/
    /dod/addons/ktpamx/logs/
    /dod/addons/ktpamx/data/
    /dod/test_server.cfg
    /dod/ktp_hud_test.cfg
    /dod/addons/ktpamx/configs/discord.ini
    /dod/addons/ktpamx/configs/ac.ini
    /dod/addons/ktpamx/configs/ktp_file.ini
    /dod/addons/ktpamx/configs/reservations.ini
    /dod/addons/ktpamx/configs/ktp_timed_bans.ini
    /dod/addons/ktpamx/configs/ktp_timed_bans.ini.tmp
    '*.test-backup'
    /dod/addons/ktpamx/plugins/KTPMatchHandler.amxx
    /dod/addons/ktpamx/plugins/KTPHudObserver.amxx
    /dod/addons/ktpamx/plugins/KTPWitness.amxx
)

if [ "${1:-}" = "--excludes" ]; then
    printf '%s\n' "${EXCLUDES[@]}"
    exit 0
fi

default_sf="${KTP_HLDS_SERVERFILES:?KTP_HLDS_SERVERFILES must be set by the workflow}"
sf="${KTP_TIER2_RUNNER_SERVERFILES:-$default_sf}"
sf="${sf%/}"
runner="${RUNNER_NAME:-}"

if [ ! -d "$sf" ]; then
    echo "::error::serverfiles tree $sf does not exist on runner ${runner:-?}"
    exit 1
fi

# The stage manifest and the heartbeat marker are both found at dirname(tree),
# so a tree anywhere else would be checked against nothing and stamp a marker
# the heartbeat never reads.
if [ "$(dirname "$sf")" != "$(dirname "${default_sf%/}")" ]; then
    echo "::error::$sf must sit beside $default_sf (same parent), where the stage manifest and last-run marker live"
    exit 1
fi

owner_file="$sf/.tier2-runner"
if [ -f "$owner_file" ]; then
    owner="$(head -n 1 "$owner_file" | tr -d '[:space:]')"
    if [ -z "$runner" ] || [ "$owner" != "$runner" ]; then
        echo "::error::$sf belongs to runner '$owner', not '${runner:-<unset>}'. Set KTP_TIER2_RUNNER_SERVERFILES in this runner's .env."
        exit 1
    fi
fi

src="${KTP_TIER2_MIRROR_FROM:-}"
if [ -n "$src" ]; then
    src="${src%/}"
    if [ "$src" = "$sf" ]; then
        echo "::error::KTP_TIER2_MIRROR_FROM is this runner's own tree ($sf)"
        exit 1
    fi
    if [ ! -x "$src/hlds_linux" ]; then
        echo "::error::mirror source $src has no hlds_linux; refusing to mirror an empty or wrong tree over $sf"
        exit 1
    fi
    args=(-a --delete)
    for e in "${EXCLUDES[@]}"; do args+=(--exclude="$e"); done
    rsync "${args[@]}" --itemize-changes "$src/" "$sf/" | sed 's/^/mirror: /'
    echo "Refreshed $sf from $src."
fi

if [ "$sf" != "${default_sf%/}" ]; then
    echo "KTP_HLDS_SERVERFILES=$sf" >> "${GITHUB_ENV:?GITHUB_ENV must be set}"
fi
echo "Runner ${runner:-?} uses $sf."
