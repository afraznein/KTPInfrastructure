#!/bin/bash
# Offsite copy of the LAN app's uploads (photos and demo zips), to the
# shell-less archive target.
#
# WHY. lan-web keeps what people upload under /var/lib/lan-web, outside the code
# tree so a redeploy never wipes it. /opt/ktp-backup.sh dumps the ktp_lan rows
# that POINT at those files and nothing copies the files themselves, so a lost
# disk would leave a gallery and a demo list whose every link 404s. The uploads
# cannot be regenerated: a demo zip is often the only copy a team kept.
#
# ADDITIVE ONLY. It never deletes on the far side, so a file removed here --
# by mistake, or by a staff takedown -- stays in the offsite copy until someone
# removes it there by hand. A backup that mirrors deletions propagates the
# accident it exists to survive. That includes photo takedowns, which is a
# disclosure question for the operator, not something this script decides.
#
# SHELL-LESS TARGET ONLY, like ktp-corpus-offsite.sh. The archive box speaks
# rsync/SFTP and has no general shell, so every check goes through the rsync
# protocol: --mkpath replaces a remote mkdir, and a dry-run itemize replaces a
# far-side existence loop.
#
# NO HOSTNAMES OR CREDENTIALS IN THIS FILE. This repository is public. Targets
# come from the environment; the script refuses rather than guessing.
#
#   KTP_LAN_UPLOADS_ROOT        lan-web's state dir (default /var/lib/lan-web)
#   KTP_LAN_UPLOADS_SUBDIRS     what under it to copy (default "photos demos")
#   KTP_OFFSITE_RSYNC_HOSTS     shell-less target(s), user@host
#   KTP_OFFSITE_RSYNC_RSH       transport for those, e.g. ssh with port/key
#   KTP_OFFSITE_RSYNC_LAN_DIR   destination directory -- its OWN, never the
#                               demo, DB or corpus one
#
# Dry run is the default; --commit moves bytes, matching ktp-corpus-offsite.sh.
#
#   --purge <photos|demos>/<name>   delete ONE file (and a photo's thumbnail)
#   from the far side, for a privacy takedown. Refuses while the file still
#   exists here. Dry run unless --commit too. docs/BACKUP_SCOPE.md §1.3.

set -uo pipefail

ROOT="${KTP_LAN_UPLOADS_ROOT:-/var/lib/lan-web}"
SUBDIRS="${KTP_LAN_UPLOADS_SUBDIRS:-photos demos}"
RSYNC_HOSTS="${KTP_OFFSITE_RSYNC_HOSTS:-}"
RSYNC_RSH="${KTP_OFFSITE_RSYNC_RSH:-}"
DEST="${KTP_OFFSITE_RSYNC_LAN_DIR:-}"
MANIFEST_NAME="ktp-lan-uploads-manifest.txt"

COMMIT=0
PURGE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --commit) COMMIT=1 ;;
        --purge) [ $# -ge 2 ] || { echo "[lan-offsite] FAILED: --purge needs a path" >&2; exit 2; }
                 PURGE="$2"; shift ;;
        -h|--help) sed -n '2,38p' "$0"; exit 0 ;;
        *) echo "[lan-offsite] FAILED: unknown argument $1" >&2; exit 2 ;;
    esac
    shift
done

fail() { echo "[lan-offsite] FAILED: $*" >&2; exit 1; }

[ -n "$RSYNC_HOSTS" ] || fail "KTP_OFFSITE_RSYNC_HOSTS is unset. Refusing to guess a target."
[ -n "$RSYNC_RSH" ]   || fail "KTP_OFFSITE_RSYNC_RSH is unset. Refusing to guess a transport."
[ -n "$DEST" ]        || fail "KTP_OFFSITE_RSYNC_LAN_DIR is unset. Refusing to guess a path."
for other in KTP_OFFSITE_RSYNC_DIR KTP_OFFSITE_RSYNC_DB_DIR KTP_OFFSITE_RSYNC_CORPUS_DIR; do
    [ "${!other:-}" != "$DEST" ] \
        || fail "KTP_OFFSITE_RSYNC_LAN_DIR equals $other; each leg needs its own directory."
done
[ -d "$ROOT" ] || fail "source $ROOT does not exist"
for d in $SUBDIRS; do
    [ -d "$ROOT/$d" ] || fail "source $ROOT/$d does not exist -- refusing to back up a partial set"
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# ---------------------------------------------------------------- purge
# The one far-side delete, for a privacy takedown. The target has no shell, so
# it syncs an EMPTY directory with --delete, filtered to the one name: files the
# filter excludes are never deleted, so nothing else in the directory can go.
if [ -n "$PURGE" ]; then
    case "$PURGE" in
        *..*) fail "--purge $PURGE: '..' is not allowed" ;;
    esac
    [[ "$PURGE" =~ ^(photos|demos)/[A-Za-z0-9][A-Za-z0-9._-]*$ ]] \
        || fail "--purge takes one file directly under photos/ or demos/, e.g. demos/000123.zip"
    SUB="${PURGE%%/*}"
    NAMES=("${PURGE#*/}")
    # A photo's thumbnail is the same picture, so it goes too.
    [ "$SUB" = photos ] && NAMES+=("${NAMES[0]%.*}-thumb.jpg")
    for n in "${NAMES[@]}"; do
        [ ! -e "$ROOT/$SUB/$n" ] \
            || fail "$SUB/$n still exists here -- take it down on the site first, or tonight's run re-adds it"
    done
    mkdir "$WORK/empty"
    FILTERS=()
    for n in "${NAMES[@]}"; do FILTERS+=(--include="/$n"); done
    FILTERS+=(--exclude='*')
    RC=0
    for H in $RSYNC_HOSTS; do
        rsync --list-only -e "$RSYNC_RSH" "$H:$DEST/$SUB/" > "$WORK/before.txt" 2>"$WORK/list.err" \
            || { echo "[lan-offsite] $H: cannot list $DEST/$SUB: $(head -1 "$WORK/list.err")" >&2; RC=1; continue; }
        PRESENT=()
        for n in "${NAMES[@]}"; do
            awk '{print $NF}' "$WORK/before.txt" | grep -qxF "$n" && PRESENT+=("$n")
        done
        if [ ${#PRESENT[@]} -eq 0 ]; then
            echo "[lan-offsite] $H: $PURGE is not on the far side; nothing to purge"
            continue
        fi
        echo "[lan-offsite] $H: on the far side: ${PRESENT[*]}"
        if [ "$COMMIT" != "1" ]; then
            rsync -rvn --delete -e "$RSYNC_RSH" "${FILTERS[@]}" "$WORK/empty/" "$H:$DEST/$SUB/" \
                > "$WORK/dry.txt" 2>&1 \
                || { echo "[lan-offsite] $H: purge dry run failed: $(head -1 "$WORK/dry.txt")" >&2; RC=1; continue; }
            grep '^deleting ' "$WORK/dry.txt" | sed 's/^/    WOULD: /'
            continue
        fi
        rsync -r --delete -e "$RSYNC_RSH" "${FILTERS[@]}" "$WORK/empty/" "$H:$DEST/$SUB/" \
            || { echo "[lan-offsite] $H: purge rsync reported failure" >&2; RC=1; continue; }
        rsync --list-only -e "$RSYNC_RSH" "$H:$DEST/$SUB/" > "$WORK/after.txt" 2>/dev/null \
            || { echo "[lan-offsite] $H: cannot re-list $DEST/$SUB to verify" >&2; RC=1; continue; }
        LEFT=$(awk '{print $NF}' "$WORK/after.txt" | grep -xF -f <(printf '%s\n' "${NAMES[@]}") || true)
        if [ -n "$LEFT" ]; then
            echo "[lan-offsite] $H: still present after purge: $LEFT" >&2; RC=1
        else
            echo "[lan-offsite] $H: purged ${PRESENT[*]}; verified absent, $(grep -vc '^d' "$WORK/after.txt") other file(s) untouched"
        fi
    done
    [ "$COMMIT" = "1" ] || echo "[lan-offsite] DRY RUN -- nothing deleted (pass --commit)"
    [ "$RC" -eq 0 ] || fail "purge of $PURGE incomplete"
    exit 0
fi

# .part is an upload still spooling; .strip is a photo mid-rewrite. Both are
# renamed away within seconds, so copying one ships a file that never existed.
for d in $SUBDIRS; do
    find "$ROOT/$d" -type f ! -name '*.part' ! -name '*.strip' -printf '%P\n' \
        | sed "s|^|$d/|"
done | LC_ALL=C sort > "$WORK/rel.txt"

COUNT=$(wc -l < "$WORK/rel.txt")
[ "$COUNT" -gt 0 ] || fail "no files under $ROOT ($SUBDIRS) -- refusing to report success on an empty set"
BYTES=$( (cd "$ROOT" && tr '\n' '\0' < "$WORK/rel.txt" | du -cb --files0-from=- 2>/dev/null) | tail -1 | cut -f1)
echo "[lan-offsite] selected $COUNT file(s), $(( BYTES / 1024 / 1024 )) MB"
for d in $SUBDIRS; do
    echo "[lan-offsite]     $d: $(grep -c "^$d/" "$WORK/rel.txt")"
done

{
    echo "# ktp-lan-offsite manifest -- $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
    echo "# $COUNT file(s), $BYTES bytes; path<TAB>size"
    (cd "$ROOT" && while IFS= read -r f; do printf '%s\t%s\n' "$f" "$(stat -c %s "$f")"; done < "$WORK/rel.txt")
} > "$WORK/$MANIFEST_NAME"

if [ "$COMMIT" != "1" ]; then
    echo "[lan-offsite] DRY RUN -- nothing will be copied (pass --commit)"
    echo "[lan-offsite] first 5:"
    head -5 "$WORK/rel.txt" | sed 's/^/    /'
    echo "[lan-offsite] targets that WOULD be written: $RSYNC_HOSTS -> $DEST"
    echo "[lan-offsite] manifest that WOULD ship beside them: $MANIFEST_NAME"
    exit 0
fi

RC=0
for H in $RSYNC_HOSTS; do
    echo "[lan-offsite] --- $H (rsync-only target)"
    # --checksum so a zip truncated by an earlier interrupted run is re-sent,
    # not skipped forever on a plausible size and a fresh mtime.
    rsync -a --checksum --mkpath --partial --human-readable -e "$RSYNC_RSH" \
          --files-from="$WORK/rel.txt" "$ROOT/" "$H:$DEST/" \
        || { echo "[lan-offsite] $H: rsync reported failure" >&2; RC=1; continue; }

    # Any itemized file line is a file missing or different on arrival.
    rsync -ani -e "$RSYNC_RSH" --files-from="$WORK/rel.txt" "$ROOT/" "$H:$DEST/" \
          > "$WORK/verify.out" 2>&1
    VRC=$?
    DIFFS=$(grep -E '^[<>ch.*][fL]' "$WORK/verify.out" || true)
    if [ "$VRC" -ne 0 ]; then
        echo "[lan-offsite] $H: verify pass could not run (rsync exit $VRC)" >&2
        head -3 "$WORK/verify.out" | sed 's/^/    /' >&2
        RC=1
    elif [ -z "$DIFFS" ]; then
        echo "[lan-offsite] $H: $COUNT/$COUNT verified by rsync itemize"
        rsync -a -e "$RSYNC_RSH" "$WORK/$MANIFEST_NAME" "$H:$DEST/$MANIFEST_NAME" \
            || { echo "[lan-offsite] $H: manifest ship failed" >&2; RC=1; }
    else
        echo "[lan-offsite] $H: $(printf '%s\n' "$DIFFS" | grep -c .) of $COUNT file(s) missing or different on arrival" >&2
        printf '%s\n' "$DIFFS" | head -5 | sed 's/^/    /' >&2
        RC=1
    fi
done

if [ "$RC" -ne 0 ]; then
    echo "[lan-offsite] FAILED: at least one target is incomplete" >&2
    exit 1
fi
echo "[lan-offsite] OK: $COUNT file(s) verified on every target"
exit 0
