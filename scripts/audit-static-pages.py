#!/usr/bin/env python3
"""Read-only drift check: does each tracked static page match what its public URL serves?

Nothing under sites/ deploys itself (sites/README.md). A page reaches production
by a hand copy to the data server, so a merged fix can sit unpublished, and a
hand edit on the box can sit untracked, with nothing reporting either. This
fetches each page's public URL and compares the md5 of the bytes served with
the md5 of the tracked file.

Read-only: one HTTPS GET per page, nothing written anywhere unless --out is
given, and then only that file. It never touches the box.

Usage:
    python3 audit-static-pages.py [--out report.md] [--timeout SECONDS]

Exit (the fleet standard, scripts/README.md "Exit codes"):
      0 = every page fetched and every page matches
      1 = a page differs from its tracked copy, every page fetched
      2 = could not look: a page could not be fetched, or a tracked file is
          missing. Differences on the pages that WERE fetched are still printed.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ktp_exit_codes  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

# Tracked file -> the public URL that serves it byte for byte. Where each lives
# on the box is recorded in sites/README.md.
PAGES = {
    "sites/netcode/index.html": "https://fastdl.ktpdod.com/netcode/",
    "sites/fastdl/index.html": "https://fastdl.ktpdod.com/",
}

# HTML under sites/ that is deliberately not compared, and why.
NOT_SERVED_AS_TRACKED = {
    "sites/wsdod-lan-2026/design/prototype.html":
        "source for build_site.py; lan-web serves the built dist/, not this file",
    "sites/support-web/design/prototype.html":
        "design mockup of the retired support app; nothing serves it",
    "sites/support-web/app/templates/index.html":
        "template of the retired support app; its vhost is gone",
}

USER_AGENT = "ktp-static-page-drift/1"


def fetch(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise urllib.error.HTTPError(url, resp.status, "not 200", resp.headers, None)
        return resp.read()


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def check(pages: dict[str, str], timeout: float, fetcher=fetch) -> tuple[list[str], int, int]:
    """Return (report lines, drifted count, could-not-look count)."""
    lines, drifted, blind = [], 0, 0
    for rel, url in pages.items():
        path = REPO / rel
        if not path.is_file():
            lines.append("COULD NOT LOOK  %s  tracked file missing" % rel)
            blind += 1
            continue
        tracked = md5(path.read_bytes())
        try:
            served = md5(fetcher(url, timeout))
        except Exception as exc:  # any fetch failure is no verdict for this page
            lines.append("COULD NOT LOOK  %s  %s: %s" % (rel, url, exc))
            blind += 1
            continue
        if served == tracked:
            lines.append("MATCH           %s  %s  %s" % (rel, url, tracked))
        else:
            lines.append("DRIFT           %s  %s  tracked %s, served %s"
                         % (rel, url, tracked, served))
            drifted += 1
    return lines, drifted, blind


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    ap.add_argument("--out", help="also write the report to this file")
    ap.add_argument("--timeout", type=float, default=20.0)
    args = ap.parse_args(argv)

    lines, drifted, blind = check(PAGES, args.timeout, fetcher=fetch)
    lines.append("pages reached: %d/%d" % (len(PAGES) - blind, len(PAGES)))
    report = "\n".join(lines) + "\n"
    sys.stdout.write(report)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8", newline="\n")
    return ktp_exit_codes.verdict(found=bool(drifted), could_not_look=bool(blind))


if __name__ == "__main__":
    ktp_exit_codes.run(main)
