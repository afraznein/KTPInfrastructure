#!/usr/bin/env python3
"""ktp-lan-web-health -- did the lan-web deploy land on a service that works?

Reads, on stdin, the body of GET /health followed by one last line holding the
HTTP status code (curl -w '\n%{http_code}'). Passes only on a 200 whose JSON
says "status": "ok" and whose "migration" is the newest file in this
checkout's sites/lan-web/migrations.

A service that starts and answers 500 or 503 on every request is still
`active` and its files still match, so the restart and the drift check cannot
see it; this is the step that can.

Usage: ktp-lan-web-health.py [--allow-behind]
  --allow-behind  a migration older than the checkout's newest is a warning,
                  for a deploy run with --allow-pending-migrations

Exit codes (scripts/README.md standard; the reason is printed):
  0  healthy
  1  the service answered, and the answer is not healthy
  2  no answer at all (curl failed, or nothing came back)
"""
from __future__ import annotations

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIG_DIR = os.environ.get("LAN_WEB_MIGRATIONS",
                         os.path.join(REPO_ROOT, "sites", "lan-web", "migrations"))
EXIT_OK, EXIT_UNHEALTHY, EXIT_COULD_NOT_LOOK = 0, 1, 2


def newest_migration(mig_dir: str = MIG_DIR) -> str | None:
    names = sorted(n for n in os.listdir(mig_dir) if n.endswith(".sql"))
    return names[-1] if names else None


def verdict(raw: str, newest: str | None, allow_behind: bool = False) -> tuple[int, str]:
    body, _, code = (raw or "").rstrip("\n").rpartition("\n")
    code = code.strip()
    if not code.isdigit() or code == "000":
        return EXIT_COULD_NOT_LOOK, f"/health gave no answer: {(raw or '').strip()[:200]!r}"
    if code != "200":
        return EXIT_UNHEALTHY, f"/health answered HTTP {code or 'nothing'}: {body.strip()[:200]}"
    try:
        doc = json.loads(body)
    except ValueError:
        return EXIT_UNHEALTHY, f"/health answered 200 but not JSON: {body.strip()[:200]}"
    if not isinstance(doc, dict) or doc.get("status") != "ok":
        return EXIT_UNHEALTHY, f"/health status is {doc.get('status') if isinstance(doc, dict) else doc!r}"
    landed = doc.get("migration")
    if newest and landed != newest:
        msg = f"schema is at {landed!r}, this checkout's newest migration is {newest!r}"
        if allow_behind:
            return EXIT_OK, f"healthy; WARNING: {msg}"
        return EXIT_UNHEALTHY, msg
    return EXIT_OK, f"healthy, schema at {landed!r}"


def main(argv: list[str]) -> int:
    allow = "--allow-behind" in argv[1:]
    rc, msg = verdict(sys.stdin.read(), newest_migration(), allow)
    print(f"health: {msg}", file=sys.stderr if rc else sys.stdout)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
