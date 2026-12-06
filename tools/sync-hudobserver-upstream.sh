#!/bin/bash
# Keep a read-only checkout of JimmyLockhart65616/DoD-hud-observer and report what moved.
#
#   tools/sync-hudobserver-upstream.sh <dir>     e.g. ../KTPHudObserver/upstream
#
# KTPHudObserver is maintained outside our repos, so without a local checkout there is
# nothing to review and a staged binary can drift behind upstream unnoticed.
# This does not compile or stage anything; tier2-integration.yml rebuilds from master.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 <checkout-dir>" >&2; exit 2; }
dir=$1
[ -d "$dir/.git" ] || git clone https://github.com/JimmyLockhart65616/DoD-hud-observer.git "$dir"
before=$(git -C "$dir" rev-parse --short HEAD)
git -C "$dir" fetch --quiet origin
git -C "$dir" log --oneline "$before"..origin/HEAD | sed 's/^/  new: /'
git -C "$dir" merge --quiet --ff-only origin/HEAD 2>/dev/null || {
    echo "!! $dir has local changes or diverged -- resolve by hand"; exit 1; }
after=$(git -C "$dir" rev-parse --short HEAD)
ver=$(grep -oE '#define VERSION "[^"]+"' "$dir/KTPHudObserver.sma" | head -1 | sed -E 's/.*"([^"]+)".*/\1/')
if [ "$before" = "$after" ]; then echo "already current: $after (v$ver)"; else echo "updated $before -> $after (v$ver)"; fi
