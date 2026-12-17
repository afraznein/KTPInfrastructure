#!/usr/bin/env python3
"""lan-log-mask-invites -- one-off: mask invite tokens already in dodworldseries.com's nginx logs.

Two formats, one run each:

  --format lanweb (default, --log /var/log/nginx/dodworldseries.access.log)
      The site's own `lanweb_insights` log wrote `$uri` in full until the
      vhost's `$lanweb_log_uri` map was installed. Only the request path is
      rewritten, to `/invite/<redacted>`, the exact form nginx now writes.
  --format combined (--log /var/log/nginx/access.log)
      Before the site had its own log, its requests went to nginx's default
      combined log, which keeps the full request line AND the full referrer, so
      a token sits in either. Every `/invite/<token>` on the line is rewritten;
      a query string after it is kept.

Run it AFTER the masking config is loaded (`nginx -t` and a reload), or new
tokens keep arriving behind it. Without --apply it only counts.

For each log file holding at least one token line, --apply:
  1. copies it with `cp -a` to BACKUP_DIR (mode, owner and times kept) and
     checks the copy's md5 equals the original;
  2. writes the masked bytes to a temp file beside it (gzip again for .gz),
     gives it the original's owner, mode and times, and renames it into place;
  3. for the live log only: signals nginx to reopen its logs, then appends any
     lines nginx wrote to the old file between the read and the reopen;
  4. re-reads the file: 0 token lines must remain, and the masked-line count
     must equal the token lines found plus any masked lines already there.

Never prints a token or an address: counts and paths only.

Usage: lan-log-mask-invites.py [--format lanweb|combined] [--log PATH] [--backup-dir DIR] [--apply]

Exit codes (scripts/README.md standard):
  0  no token line left in any file (after --apply), or none found (dry run)
  1  token lines found (dry run), or a token line survived --apply
  2  could not look: no log file, a file could not be read or written, or a
     backup did not verify
  3  refused: --apply while `nginx -T` shows a config that does not mask invites
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import gzip
import hashlib
import os
import re
import subprocess
import sys
import tempfile

DEFAULT_LOG = "/var/log/nginx/dodworldseries.access.log"
BACKUP_DIR = "/root/netcode-backups"
MASK = b"/invite/<redacted>"

# lanweb: TIME ADDR "METHOD PATH" ...; only the request path is rewritten. nginx escapes `"`
# inside $uri as \x22, so the path cannot run past its closing quote.
# combined: raw request line and full referrer, so a token ends at / ? # space or quote.
FORMATS = {
    "lanweb": (re.compile(rb'^(\S+ \S+ "[A-Za-z]+ )/invite/(?!<redacted>[/"])[^/"]+', re.I),
               re.compile(rb'^\S+ \S+ "[A-Za-z]+ /invite/<redacted>[/"]'), 1),
    "combined": (re.compile(rb'()/invite/(?!<redacted>[/"?# ])[^/"?#\s]+', re.I),
                 re.compile(rb'/invite/<redacted>[/"?# ]'), 0),
}


def mask_line(line: bytes, fmt: str = "lanweb") -> bytes:
    token, _, n = FORMATS[fmt]
    return token.sub(rb"\1" + MASK, line, count=n)


def count(lines, fmt: str = "lanweb") -> tuple[int, int, int]:
    """-> (lines, token lines, masked lines)."""
    token, masked, _ = FORMATS[fmt]
    n = tok = done = 0
    for line in lines:
        n += 1
        if token.search(line):
            tok += 1
        elif masked.search(line):
            done += 1
    return n, tok, done


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        raw = fh.read()
    return gzip.decompress(raw) if path.endswith(".gz") else raw


def log_files(base: str) -> list[str]:
    return [p for p in [base] + sorted(glob.glob(base + ".*")) if os.path.isfile(p)]


def md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def backup(path: str, folder: str, stamp: str) -> str:
    dest = os.path.join(folder, f"{os.path.basename(path)}.bak-{stamp}-pre-invitemask")
    if os.path.exists(dest):
        raise OSError(f"backup {dest} already exists")
    subprocess.run(["cp", "-a", path, dest], check=True)
    if md5(dest) != md5(path):
        raise OSError(f"backup {dest} does not match {path}")
    return dest


def replace_with(path: str, data: bytes, keep_times: bool) -> None:
    st = os.stat(path)
    fd, tmp = tempfile.mkstemp(prefix=".invitemask.", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(gzip.compress(data) if path.endswith(".gz") else data)
        os.chown(tmp, st.st_uid, st.st_gid)
        os.chmod(tmp, st.st_mode & 0o7777)
        if keep_times:
            os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def mask(data: bytes, fmt: str = "lanweb") -> bytes:
    return b"".join(mask_line(x, fmt) for x in data.splitlines(keepends=True))


def reopen_nginx() -> None:
    subprocess.run(["nginx", "-s", "reopen"], check=True)


def config_masks() -> bool:
    out = subprocess.run(["nginx", "-T"], capture_output=True, text=True)
    return out.returncode == 0 and '"$request_method $lanweb_log_uri"' in out.stdout


def mask_live(path: str, reopen, fmt: str) -> None:
    """Rewrite the file nginx is appending to, losing none of its new lines."""
    with open(path, "rb") as old:
        data = old.read()
        replace_with(path, mask(data, fmt), keep_times=False)
        reopen()
        tail = old.read()   # written to the old inode before the reopen landed
    if tail:
        with open(path, "ab") as fh:
            fh.write(mask(tail, fmt))


def main(argv=None, reopen=reopen_nginx, masks=config_masks) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--format", choices=sorted(FORMATS), default="lanweb")
    ap.add_argument("--log", default=DEFAULT_LOG)
    ap.add_argument("--backup-dir", default=BACKUP_DIR)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)

    files = log_files(a.log)
    if not files:
        print(f"lan-log-mask-invites: no log at {a.log}")
        return 2
    if a.apply and not masks():
        print("lan-log-mask-invites: refused: `nginx -T` does not log $lanweb_log_uri; "
              "install the masking config and reload first")
        return 3

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    left = 0
    for f in files:
        try:
            before = count(read_bytes(f).splitlines(keepends=True), a.format)
        except (OSError, EOFError) as e:
            print(f"lan-log-mask-invites: could not read {f}: {e}")
            return 2
        lines, tok, done = before
        print(f"{f}: lines={lines} token_lines={tok} masked_lines={done}")
        if not a.apply or not tok:
            left += tok
            continue
        try:
            dest = backup(f, a.backup_dir, stamp)
            if f == a.log:
                mask_live(f, reopen, a.format)
            else:
                replace_with(f, mask(read_bytes(f), a.format), keep_times=True)
            after = count(read_bytes(f).splitlines(keepends=True), a.format)
        except (OSError, EOFError, subprocess.CalledProcessError) as e:
            print(f"lan-log-mask-invites: could not mask {f}: {e}")
            return 2
        n2, tok2, done2 = after
        if f == a.log:   # nginx keeps appending, already masked
            ok = tok2 == 0 and done2 >= done + tok and n2 >= lines
        else:
            ok = tok2 == 0 and done2 == done + tok and n2 == lines
        print(f"  backup={dest} after: lines={n2} token_lines={tok2} masked_lines={done2} "
              f"{'OK' if ok else 'MISMATCH'}")
        left += tok2
        if not ok and not tok2:
            print("lan-log-mask-invites: line counts do not reconcile; compare with the backup")
            return 1
    if left:
        print(f"lan-log-mask-invites: {left} token line(s) {'remain' if a.apply else 'found'}")
        return 1
    print("lan-log-mask-invites: 0 token lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
