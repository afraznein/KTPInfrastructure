#!/usr/bin/env bash
# deploy-lan-web — push sites/lan-web to /opt/lan-web, deliberately: app/,
# tools/, migrations/ and migrate.py.
#
# /opt/lan-web was hand-managed from June to August 2026: no deploy script, no
# drift check, 19 .deploy-bak-* directories (85 MB) as the fossil record. Two
# things went wrong in that window and both are the reason this script exists:
# the box ran a bracket.py whose fix had been on main for five days, and a
# warmup panel lived only on the box where the first rsync would have deleted
# it.
#
# So this is a deliberate deploy with a pre-flight, matching the house pattern
# (stage-wave.py, deploy-to-fleet.py, the .new + nightly-swap path) rather than
# a git pull that changes live code the moment someone commits.
#
#   ./deploy-lan-web.sh                              # dry run, shows what would change
#   ./deploy-lan-web.sh --migrations-only --apply    # ship migrations/ + migrate.py, no restart
#   ./deploy-lan-web.sh --apply                      # ship everything and restart
#
# tools/ goes with app/ because the tools import it: a reset tool one release
# behind the app turns off the wrong switches. migrations/ and migrate.py go so
# the box applies the files this checkout was reviewed with.
#
# Needs rsync, ssh and python3, so run it from WSL or the data server — not
# from Git Bash on Windows, which has none of the three.
#
# Refuses to run if the drift check reports BOX-ONLY files: --delete would
# destroy them, and "it was only on the server" is exactly how the warmup panel
# nearly went. Commit them first, or pass --force-delete-box-only if you mean it.
#
# That guard is only worth what the check can see, and it once saw seven file
# suffixes while --delete saw everything. Both now read the same
# provision/lan-web-sync.exclude, so what survives a deploy and what the
# pre-flight inspects are the same set by construction.
#
# It also refuses --apply when the source tree is not the reviewed one. SRC is a
# working tree, so without this the branch someone happened to have checked out
# decides what production runs -- and the drift check, reading the same tree,
# would call the result "in sync" afterwards. Untracked files under app/ count as
# unreviewed too, since rsync ships them. Override with
# --force-unreviewed-source, or point LAN_WEB_BASE_REF somewhere else.
#
# And it refuses --apply while any file in sites/lan-web/migrations is not
# recorded in the box's lan_schema_migrations: shipping a migration file does
# not apply it, so code would otherwise go live ahead of its schema and the
# first sign would be a 500 on the route that needs the new column. A check that
# could not run refuses too. So a release with a new migration is three steps:
# --migrations-only --apply, then migrate.py on the box (as the service, via
# systemd-run with the env file; see sites/lan-web/README.md), then --apply. Or pass
# --allow-pending-migrations if you mean it.
#
# Last, it records what it shipped in the box's deploy manifest, so
# `ktp-install --report` does not call every deployed file DRIFT. Only files whose
# last row is out of date get one. This never fails a deploy: it warns.
# --force-unreviewed-source records nothing, since no reviewed commit holds the bytes.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_HOME="$REPO_ROOT/sites/lan-web"
# >>> lan-web-sync-targets
# What a deploy ships. The drift check carries the same list as TARGETS, and a
# test holds the two equal: a path synced here and not checked there is the
# blind spot this script exists to close.
SYNC_DIRS=(app tools migrations)
SYNC_FILES=(migrate.py)
# <<< lan-web-sync-targets
BASE_REF="${LAN_WEB_BASE_REF:-origin/main}"
HOST="${DATA_SSH_HOST:-74.91.112.242}"
USER="${DATA_SSH_USER:-root}"
DST_HOME="/opt/lan-web"
UNIT="lan-web"
STAMP="$(date +%Y%m%d-%H%M%S)"
# Only the host keys pinned in config/known_hosts.fleet are accepted. The inner
# quotes keep a checkout path with spaces in one argument through ssh and rsync -e.
KNOWN_HOSTS_FLEET="$REPO_ROOT/config/known_hosts.fleet"
SSH_OPTS=(-o StrictHostKeyChecking=yes -o "UserKnownHostsFile=\"$KNOWN_HOSTS_FLEET\"")
FLEET_RSH="ssh -o StrictHostKeyChecking=yes -o 'UserKnownHostsFile=\"$KNOWN_HOSTS_FLEET\"'"

APPLY=0
FORCE=0
FORCE_SRC=0
ALLOW_PENDING=0
MIG_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --apply)                     APPLY=1 ;;
    --force-delete-box-only)     FORCE=1 ;;
    --force-unreviewed-source)   FORCE_SRC=1 ;;
    --allow-pending-migrations)  ALLOW_PENDING=1 ;;
    --migrations-only)           MIG_ONLY=1 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

if [ "$MIG_ONLY" -eq 1 ]; then
  SYNC_DIRS=(migrations)
fi
SRC_RELS=()
for d in "${SYNC_DIRS[@]}"; do
  [ -d "$SRC_HOME/$d" ] || { echo "source tree missing: $SRC_HOME/$d" >&2; exit 2; }
  SRC_RELS+=("sites/lan-web/$d")
done
for f in "${SYNC_FILES[@]}"; do
  [ -f "$SRC_HOME/$f" ] || { echo "source file missing: $SRC_HOME/$f" >&2; exit 2; }
  SRC_RELS+=("sites/lan-web/$f")
done
SRC_REL="${SRC_RELS[*]}"

# The one exclude list, read by rsync here and by the drift check when it
# decides what to look at. Two copies of this list is how the guard goes blind
# to something --delete still deletes.
EXCLUDES="$REPO_ROOT/provision/lan-web-sync.exclude"
[ -f "$EXCLUDES" ] || { echo "exclude list missing: $EXCLUDES" >&2; exit 2; }

echo "== pre-flight: drift check =="
set +e
DRIFT="$(python3 "$REPO_ROOT/scripts/ktp-lan-web-drift.py" 2>&1)"; DRIFT_RC=$?
set -e
echo "$DRIFT"

# 0 in sync, 1 drift with nothing box-only, 3 box-only present. Anything else --
# 2 from the checker, 127 from a missing python3, 1 from a traceback that never
# reached the comparison -- means we did not learn whether the box has box-only
# files, and proceeding would --delete on the strength of a question that was
# never asked.
case "$DRIFT_RC" in
  0|1|3) ;;
  *) echo >&2
     echo "drift check did not run (exit $DRIFT_RC) — refusing to deploy blind." >&2
     exit 2 ;;
esac

# The exit code and the report have to tell the same story. They are derived
# from the same comparison, so a disagreement means the checker is not the
# program we think it is -- which is exactly the state this guard failed in
# before, and the state where a green answer is worth nothing.
SAYS_BOX_ONLY=0
# A here-string, not a pipe: under pipefail a `grep -q` that matches can leave
# the writer with SIGPIPE and turn a match into a nonzero pipeline.
if grep -q '^BOX-ONLY' <<< "$DRIFT"; then SAYS_BOX_ONLY=1; fi
if { [ "$DRIFT_RC" -eq 3 ] && [ "$SAYS_BOX_ONLY" -ne 1 ]; } ||
   { [ "$DRIFT_RC" -ne 3 ] && [ "$SAYS_BOX_ONLY" -eq 1 ]; }; then
  echo >&2
  echo "drift check disagrees with itself (exit $DRIFT_RC, report says box-only=$SAYS_BOX_ONLY)" >&2
  echo "— refusing to deploy on an answer that is not self-consistent." >&2
  exit 2
fi

if [ "$DRIFT_RC" -eq 3 ] && [ "$FORCE" -ne 1 ]; then
  echo >&2
  echo "REFUSING: files exist only on the box and --delete would destroy them." >&2
  echo "Commit them, or re-run with --force-delete-box-only." >&2
  exit 1
fi

# Only --apply is gated: a dry run showing an unreviewed tree is information,
# not a deploy. An unresolvable BASE_REF is refused rather than skipped -- a
# guard that cannot run must not read as one that passed.
if [ "$APPLY" -eq 1 ] && [ "$FORCE_SRC" -ne 1 ]; then
  echo
  echo "== pre-flight: source is the reviewed tree =="
  if ! git -C "$REPO_ROOT" rev-parse --verify --quiet "$BASE_REF^{commit}" >/dev/null; then
    echo "cannot resolve $BASE_REF (fetch first, or set LAN_WEB_BASE_REF)" >&2
    echo "— refusing to deploy a tree of unknown provenance." >&2
    exit 2
  fi
  # Pinned here: a fetch by someone else mid-deploy moves BASE_REF, and the manifest
  # rows written at the end must name the commit this gate compared.
  SOURCE_COMMIT="$(git -C "$REPO_ROOT" rev-parse --verify "$BASE_REF^{commit}")"
  if git -C "$REPO_ROOT" diff --quiet "$SOURCE_COMMIT" -- "${SRC_RELS[@]}"; then
    echo "$SRC_REL matches $BASE_REF"
  else
    echo >&2
    echo "REFUSING: $SRC_REL differs from $BASE_REF — this would deploy an" >&2
    echo "unreviewed tree, and the post-deploy drift check would then call it" >&2
    echo "\"in sync\". Merge it first, or re-run with --force-unreviewed-source." >&2
    git -C "$REPO_ROOT" diff --stat "$BASE_REF" -- "${SRC_RELS[@]}" >&2
    exit 1
  fi
  # >>> lan-web-untracked-gate
  # git diff cannot see untracked files, but rsync ships them, gitignored ones
  # (.env) included. Read with the sync exclude list, so this is what rsync sends.
  set +e
  UNTRACKED="$(git -C "$REPO_ROOT" ls-files --others --exclude-from="$EXCLUDES" -- "${SRC_RELS[@]}")"
  UNTRACKED_RC=$?
  set -e
  if [ "$UNTRACKED_RC" -ne 0 ]; then
    echo "untracked-file check did not run (exit $UNTRACKED_RC) — refusing to deploy blind." >&2
    exit 2
  fi
  if [ -n "$UNTRACKED" ]; then
    echo >&2
    echo "REFUSING: $SRC_REL holds files that are not in $BASE_REF; rsync would" >&2
    echo "deploy them. Remove them, add them to lan-web-sync.exclude, or re-run" >&2
    echo "with --force-unreviewed-source." >&2
    echo "$UNTRACKED" >&2
    exit 1
  fi
  echo "$SRC_REL has no untracked files"
  # <<< lan-web-untracked-gate
fi

echo
echo "== pre-flight: migrations =="
set +e
python3 "$REPO_ROOT/scripts/ktp-lan-web-migrations.py"; MIG_RC=$?
set -e
# 0 all recorded, 1 pending, anything else could not look. Only --apply is
# stopped; a dry run reports and carries on. --migrations-only changes no
# running code, and is how a pending file reaches the box to be applied.
if [ "$MIG_RC" -ne 0 ] && [ "$APPLY" -eq 1 ] && [ "$ALLOW_PENDING" -ne 1 ] && [ "$MIG_ONLY" -ne 1 ]; then
  echo >&2
  if [ "$MIG_RC" -eq 1 ]; then
    echo "REFUSING: the box has not recorded the migrations listed above, so this" >&2
    echo "code would run against a schema it was not written for. Apply them first" >&2
    echo "(migrate.py), or re-run with --allow-pending-migrations if you mean it." >&2
    exit 1
  fi
  echo "migration check did not run (exit $MIG_RC) — refusing to deploy blind." >&2
  echo "Re-run with --allow-pending-migrations to deploy without it." >&2
  exit 2
fi
if [ "$MIG_RC" -ne 0 ] && [ "$APPLY" -eq 1 ] && [ "$MIG_ONLY" -ne 1 ]; then
  echo "WARNING: deploying with migration check exit $MIG_RC (--allow-pending-migrations)" >&2
fi

# >>> lan-web-sync-all
RSYNC_ARGS=(-e "$FLEET_RSH" -rlpt --delete --itemize-changes --exclude-from "$EXCLUDES")

# One rsync per shipped path. --delete is per directory, so it never reaches
# data/, venv/ or anything else that sits beside them in /opt/lan-web.
sync_all() {
  local d f
  for d in "${SYNC_DIRS[@]}"; do
    rsync "${RSYNC_ARGS[@]}" "$@" "$SRC_HOME/$d/" "$USER@$HOST:$DST_HOME/$d/"
  done
  for f in "${SYNC_FILES[@]}"; do
    rsync -e "$FLEET_RSH" -lpt --itemize-changes "$@" "$SRC_HOME/$f" "$USER@$HOST:$DST_HOME/$f"
  done
}
# <<< lan-web-sync-all

# >>> lan-web-record
KTP_INSTALL="${KTP_INSTALL:-/usr/local/bin/ktp-install}"

record_warn() {
  echo "WARNING: $1" >&2
  echo "The deploy itself is not affected. Until these files are recorded, ktp-install --report" >&2
  echo "on the box shows DRIFT or MISSING for them; the next deploy tries again." >&2
}

# Always returns 0: the new code is already live, so a missing row is worth a
# warning and never a failed deploy.
record_deploy() {
  local rows plan
  echo
  echo "== deploy manifest =="
  if [ "$FORCE_SRC" -eq 1 ]; then
    echo "NOT RECORDED: --force-unreviewed-source was given, so no reviewed commit holds these bytes."
    return 0
  fi
  if ! rows="$(ssh "${SSH_OPTS[@]}" "$USER@$HOST" "
      [ -x '$KTP_INSTALL' ] || { echo KTP_INSTALL=missing; exit 0; }
      grep -q -- --record-removed '$KTP_INSTALL' || { echo KTP_INSTALL=old; exit 0; }
      echo KTP_INSTALL=ok
      m=/usr/local/share/ktp-infra/DEPLOYED.tsv
      [ \"\$(id -u)\" -eq 0 ] || m=\"\$HOME/.ktp/DEPLOYED.tsv\"
      m=\"\${KTP_MANIFEST:-\$m}\"
      [ ! -e \"\$m\" ] || cat \"\$m\"")"; then
    record_warn "could not read the deploy manifest on the box; nothing was recorded."
    return 0
  fi
  case "${rows%%$'\n'*}" in
    KTP_INSTALL=ok) ;;
    KTP_INSTALL=old)
      record_warn "$KTP_INSTALL on the box is too old to record a deploy (it has no --record-removed); install the current scripts/ktp-install. Nothing was recorded."
      return 0 ;;
    *)
      record_warn "$KTP_INSTALL is not on the box; nothing was recorded."
      return 0 ;;
  esac
  if ! plan="$(python3 "$REPO_ROOT/scripts/ktp-lan-web-record.py" --commit "$SOURCE_COMMIT" \
        --home "$DST_HOME" --ktp-install "$KTP_INSTALL" "${SRC_RELS[@]}" <<< "$rows")"; then
    record_warn "could not work out which files to record; nothing was recorded."
    return 0
  fi
  if [ -z "$plan" ]; then
    echo "every shipped file is already recorded"
    return 0
  fi
  ssh "${SSH_OPTS[@]}" "$USER@$HOST" "bash -s" <<< "$plan" \
    || record_warn "some files were not recorded; the reasons are above."
  return 0
}
# <<< lan-web-record

if [ "$APPLY" -ne 1 ]; then
  echo
  echo "== DRY RUN — what would change =="
  sync_all --dry-run
  echo
  echo "(nothing was changed; re-run with --apply)"
  exit 0
fi

SHIPPED="${SYNC_DIRS[*]} ${SYNC_FILES[*]}"

echo
echo "== backup (a tarball, not another .deploy-bak- directory) =="
# Only what is already there: tools/ and migrations/ may never have been shipped.
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "cd $DST_HOME && have= && for p in $SHIPPED; do [ -e \"\$p\" ] && have=\"\$have \$p\"; done; \
  tar czf /root/lan-web-app-$STAMP.tgz \$have && ls -l /root/lan-web-app-$STAMP.tgz"

echo
echo "== deploy =="
sync_all
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "cd $DST_HOME && chown -R lanweb:lanweb $SHIPPED && \
  find $SHIPPED -type f -exec chmod 644 {} + && \
  find $SHIPPED -type d -exec chmod 755 {} +"

if [ "$MIG_ONLY" -eq 1 ]; then
  echo
  echo "migrations shipped; the service was not restarted and nothing was applied."
  echo "Next, on the box: apply them with migrate.py, then re-run this with --apply."
  echo "Run it as the service, or it reads the development defaults (sites/lan-web/README.md):"
  echo "  systemd-run --quiet --wait --pipe --collect -p EnvironmentFile=/etc/ktp/lan-web.env \\"
  echo "    -p User=lanweb -p WorkingDirectory=$DST_HOME $DST_HOME/venv/bin/python migrate.py"
  record_deploy
  exit 0
fi

echo
echo "== restart =="
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "systemctl restart $UNIT && sleep 3 && systemctl is-active $UNIT"

echo
echo "== verify: serving, and in sync =="
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "curl -sS -o /dev/null -w 'lan-web http %{http_code}\n' http://127.0.0.1:8099/"
set +e
HEALTH="$(ssh "${SSH_OPTS[@]}" "$USER@$HOST" "curl -sS -m 10 -w '\n%{http_code}' http://127.0.0.1:8099/health")"
echo "$HEALTH"
HEALTH_ARGS=()
[ "$ALLOW_PENDING" -eq 1 ] && HEALTH_ARGS=(--allow-behind)
printf '%s\n' "$HEALTH" | python3 "$REPO_ROOT/scripts/ktp-lan-web-health.py" "${HEALTH_ARGS[@]}"
HEALTH_RC=$?
python3 "$REPO_ROOT/scripts/ktp-lan-web-drift.py"; VERIFY_RC=$?
set -e
# The deploy already happened; a nonzero here is a report, not a reason to die
# under set -e with no explanation of which of the four answers it was.
case "$VERIFY_RC" in
  0) echo "post-deploy: in sync" ;;
  1) echo "post-deploy: drift remains (nothing box-only) — see above" >&2 ;;
  3) echo "post-deploy: BOX-ONLY files remain — see above" >&2 ;;
  *) echo "post-deploy: drift check did not run (exit $VERIFY_RC)" >&2 ;;
esac
record_deploy
if [ "$HEALTH_RC" -ne 0 ]; then
  echo "post-deploy: the service is NOT healthy — see the health line above" >&2
  exit 4
fi
exit "$VERIFY_RC"
