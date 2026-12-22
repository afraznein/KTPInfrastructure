#!/usr/bin/env python3
"""ktp-lan-web-record -- which deploy-manifest rows does a lan-web deploy owe?

    ktp-lan-web-record.py --commit SHA --home /opt/lan-web SRC_REL... < DEPLOYED.tsv

deploy-lan-web.sh calls this after a deploy with the box's manifest on stdin. It
prints a bash script for the box: one `ktp-install --record-only` per shipped file
whose last row is not already these bytes from this path, and one `--record-removed`
per recorded file the deploy deleted. It prints nothing when no row is owed.

It contacts no host and decides nothing on trust: every command carries the blob's
md5, and ktp-install on the box hashes the file before it writes the row.

Exit: 0 the plan is complete (or empty), 2 it could not be made.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import posixpath
import shlex
import subprocess
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPTS)
SOURCE_REPO = "KTPInfrastructure"
SRC_HOME = "sites/lan-web"
KTP_INSTALL = "/usr/local/bin/ktp-install"
# ktp-install's tombstone: the path was already recorded as removed.
REMOVED_MD5 = "0" * 32


def _load_drift():
    spec = importlib.util.spec_from_file_location(
        "ktp_lan_web_drift_for_record", os.path.join(SCRIPTS, "ktp-lan-web-drift.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def not_shipped(drift, rel, excludes):
    """True when lan-web-sync.exclude keeps this path out of the rsync."""
    dirs, files = excludes
    parts = rel.split("/")
    return (any(drift._excluded_dir(p, dirs) for p in parts[:-1])
            or drift._excluded_file(parts[-1], files))


def blobs(repo_root, commit, src_rels):
    """{source path: md5 of its blob} for every regular file at `commit` under src_rels."""
    listing = subprocess.run(["git", "-C", repo_root, "ls-tree", "-r", "-z", commit, "--", *src_rels],
                             check=True, capture_output=True).stdout
    wanted = []
    for entry in listing.split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            mode, _, oid = meta.split()
            if mode in (b"100644", b"100755"):
                wanted.append((path.decode("utf-8"), oid))
    out = subprocess.run(["git", "-C", repo_root, "cat-file", "--batch"], check=True, capture_output=True,
                         input=b"".join(oid + b"\n" for _, oid in wanted)).stdout
    result, at = {}, 0
    for path, oid in wanted:
        end = out.index(b"\n", at)
        got, kind, size = out[at:end].split()
        if got != oid or kind != b"blob":
            raise ValueError("git cat-file answered %r for %s" % (out[at:end], path))
        start = end + 1
        result[path] = hashlib.md5(out[start:start + int(size)]).hexdigest()
        at = start + int(size) + 1
    return result


def last_rows(lines, home):
    """{installed path under home: its last row's columns}."""
    last = {}
    for line in lines:
        cols = line.rstrip("\n").split("\t")
        if len(cols) == 8 and cols[0].startswith(home + "/"):
            last[cols[0]] = cols
    return last


def plan(shipped, last, src_rels, commit, home, skip):
    """(commands, notes). `shipped` maps source path to blob md5; `skip` says what rsync leaves alone."""
    commands, notes, held = [], [], set()
    for src, md5 in sorted(shipped.items()):
        rel = posixpath.relpath(src, SRC_HOME)
        if skip(rel):
            continue
        dest = "%s/%s" % (home, rel)
        held.add(dest)
        row = last.get(dest)
        if row and row[1] == md5 and row[2].rsplit("/", 1)[-1] == SOURCE_REPO and row[4] == src:
            continue
        commands.append(["--record-only", "--source-repo", SOURCE_REPO, "--commit", commit,
                         "--src", src, "--blob-md5", md5, "--dest", dest])
    scope = ["%s/%s" % (home, posixpath.relpath(r, SRC_HOME)) for r in src_rels]
    for dest, row in sorted(last.items()):
        if dest in held or row[1] == REMOVED_MD5 or skip(posixpath.relpath(dest, home)):
            continue
        if not any(dest == s or dest.startswith(s + "/") for s in scope):
            continue
        if row[2].rsplit("/", 1)[-1] != SOURCE_REPO:
            notes.append("%s was recorded from %s, so its row is left alone" % (dest, row[2]))
            continue
        commands.append(["--record-removed", "--source-repo", SOURCE_REPO, "--commit", commit, "--dest", dest])
    return commands, notes


def render(commands, ktp_install):
    return "\n".join([
        "ok=0; bad=0",
        "r() {",
        '  if out="$(%s "$@" 2>&1 </dev/null)"; then ok=$((ok+1))' % shlex.quote(ktp_install),
        '  else bad=$((bad+1)); echo "not recorded: $out"; fi',
        "}",
        *("r " + " ".join(shlex.quote(a) for a in c) for c in commands),
        'echo "manifest: $ok row(s) written, $bad refused"',
        '[ "$bad" -eq 0 ]',
    ])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--repo", default=REPO_ROOT)
    ap.add_argument("--ktp-install", default=KTP_INSTALL)
    ap.add_argument("src_rels", nargs="+")
    a = ap.parse_args(argv)
    try:
        drift = _load_drift()
        excludes = drift.load_excludes(os.path.join(REPO_ROOT, "provision", "lan-web-sync.exclude"))
        shipped = blobs(a.repo, a.commit, a.src_rels)
        if not shipped:
            raise ValueError("%s holds nothing under %s" % (a.commit, " ".join(a.src_rels)))
        commands, notes = plan(shipped, last_rows(sys.stdin, a.home), a.src_rels, a.commit, a.home,
                               lambda rel: not_shipped(drift, rel, excludes))
    except Exception as exc:                                  # noqa: BLE001
        print("cannot work out the rows: %s" % exc, file=sys.stderr)
        return 2
    for note in notes:
        print("note: %s" % note, file=sys.stderr)
    if commands:
        print(render(commands, a.ktp_install))
    return 0


if __name__ == "__main__":
    sys.exit(main())
