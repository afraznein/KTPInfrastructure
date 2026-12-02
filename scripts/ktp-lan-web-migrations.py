#!/usr/bin/env python3
"""ktp-lan-web-migrations -- which lan-web migrations has the box not applied?

deploy-lan-web.sh syncs app/ only, so code can reach production ahead of the
schema it reads, and the first sign is a 500 on whichever route needs the new
column. This lists every file in sites/lan-web/migrations that the production
database has not recorded in lan_schema_migrations, so the deploy can stop
before that happens.

The applied list is read by the service's own interpreter, under the unit's
own EnvironmentFile and user (systemd-run), so the database it asks is the one
the app will use and no credential leaves the box or this script's output.

Reports only; refusing is deploy-lan-web.sh's job.

Exit codes -- the deploy script branches on these, so they are an interface:
  0  every migration in this checkout is recorded on the box
  1  migrations pending (listed)
  2  could not look (SSH, systemd-run, database, or an empty answer -- an
     empty applied list is never read as "nothing applied yet")
"""
from __future__ import annotations

import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIG_DIR = os.environ.get("LAN_WEB_MIGRATIONS",
                         os.path.join(REPO_ROOT, "sites", "lan-web", "migrations"))
REMOTE_APP = os.environ.get("LAN_WEB_REMOTE_HOME", "/opt/lan-web")
ENV_FILE = os.environ.get("LAN_WEB_ENV_FILE", "/etc/ktp/lan-web.env")
SERVICE_USER = os.environ.get("LAN_WEB_USER", "lanweb")

EXIT_CLEAN, EXIT_PENDING, EXIT_FAILED = 0, 1, 2

BEGIN, END, ROW = "LAN_MIGRATIONS_BEGIN", "LAN_MIGRATIONS_END", "APPLIED "

# Runs on the box from REMOTE_APP, so `app` is the deployed package.
REMOTE_PY = f"""
import pymysql
from app.config import settings
c = pymysql.connect(host=settings.db_host, port=settings.db_port, user=settings.db_user,
                    password=settings.db_password, database=settings.db_name,
                    connect_timeout=10)
with c.cursor() as cur:
    cur.execute("SELECT filename FROM lan_schema_migrations ORDER BY filename")
    rows = [r[0] for r in cur.fetchall()]
print({BEGIN!r})
for r in rows:
    print({ROW!r} + r)
print({END!r})
"""


def release_migrations(mig_dir: str) -> list[str]:
    return sorted(f for f in os.listdir(mig_dir) if f.endswith(".sql"))


def parse_applied(stdout: str) -> list[str] | None:
    """The filenames between the markers, or None when the answer is incomplete."""
    lines = [ln.rstrip("\r") for ln in stdout.splitlines()]
    if BEGIN not in lines or END not in lines:
        return None
    body = lines[lines.index(BEGIN) + 1:lines.index(END)]
    return [ln[len(ROW):] for ln in body if ln.startswith(ROW)]


def pending(release: list[str], applied: list[str]) -> list[str]:
    done = set(applied)
    return [f for f in release if f not in done]


def remote_command() -> str:
    return " ".join([
        "systemd-run", "--quiet", "--wait", "--pipe", "--collect",
        "-p", shlex.quote(f"EnvironmentFile={ENV_FILE}"),
        "-p", shlex.quote(f"User={SERVICE_USER}"),
        "-p", shlex.quote(f"WorkingDirectory={REMOTE_APP}"),
        shlex.quote(f"{REMOTE_APP}/venv/bin/python"), "-c", shlex.quote(REMOTE_PY),
    ])


def report(release: list[str], applied: list[str]) -> int:
    todo = pending(release, applied)
    ahead = sorted(set(applied) - set(release))
    newest = max(applied) if applied else "(none)"
    print(f"lan-web migrations: {len(release)} in this checkout, {len(applied)} recorded on the box "
          f"(newest {newest})")
    if ahead:
        print(f"recorded on the box but not in this checkout ({len(ahead)}):")
        for f in ahead:
            print(f"   ? {f}")
    if not todo:
        print("no pending migrations")
        return EXIT_CLEAN
    print(f"\nPENDING ({len(todo)}) -- not recorded in lan_schema_migrations:")
    for f in todo:
        print(f"   ! {f}")
    return EXIT_PENDING


def fetch_applied() -> list[str]:
    import paramiko

    host = os.environ.get("DATA_SSH_HOST", "74.91.112.242")
    user = os.environ.get("DATA_SSH_USER", "root")
    key = os.environ.get("DATA_SSH_KEY", os.path.expanduser("~/.ssh/id_ed25519"))
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(pinned_host_key_policy())
    try:
        client.connect(host, username=user, key_filename=key, timeout=30,
                       allow_agent=False, look_for_keys=False)
        _, out, err = client.exec_command(remote_command(), timeout=60)
        stdout = out.read().decode("utf-8", "replace")
        rc = out.channel.recv_exit_status()
        stderr = err.read().decode("utf-8", "replace")
    finally:
        client.close()
    applied = parse_applied(stdout)
    if rc != 0 or applied is None:
        raise RuntimeError(f"remote query exited {rc}: {stderr.strip()[-400:]}")
    return applied


def main() -> int:
    try:
        release = release_migrations(MIG_DIR)
    except OSError as exc:
        print(f"migrations directory unreadable: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if not release:
        print(f"no migrations found in {MIG_DIR} -- check the path, not the result", file=sys.stderr)
        return EXIT_FAILED
    try:
        applied = fetch_applied()
    except ImportError:
        print("paramiko not available", file=sys.stderr)
        return EXIT_FAILED
    except Exception as exc:                                  # noqa: BLE001
        print(f"check failed: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if not applied:
        print("the box reports no applied migrations -- refusing to read that as a clean slate",
              file=sys.stderr)
        return EXIT_FAILED
    return report(release, applied)


if __name__ == "__main__":
    sys.exit(main())
