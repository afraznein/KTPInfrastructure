#!/usr/bin/env python3
"""ktp-lan-traffic -- daily traffic counts for dodworldseries.com, from nginx's own log.

Reads the site's access log and its rotations (written in the `lanweb_insights`
format, sites/lan-web/deploy/nginx-lan.conf.example) and writes one JSON line per
day to the insights file the lan-web staff page reads:

    {"day": "2026-12-11", "visitors": 41, "views": 180, "groups": {"/teams": 30, ...},
     "sources": {"discord": 4}, "referrers": {"direct": 20, "search": 3, ...},
     "devices": {"phone": 19, "desktop": 22}, "not_found": 7, "server_errors": 0,
     "bot_requests": 55, "staff_visitors": 2}

What it never writes: an address, a user agent, a query string, or any path
below its first segment (so no invite token, match key or team id). A visitor is
an address + user-agent pair for one day, held in memory as a keyed hash whose
key is made at start and discarded at exit. Anyone who was served a staff page
on a day is dropped from that day entirely, public pages included. Served means
what lan-web answers a signed-in staff member: a GET or HEAD answered 200 or 304,
or a POST answered 303. A refused request is not staff: a scanner's 404 on
/admin/.env, the signed-out 303 to /login, the 403 for a signed-in non-staff
account, and nginx's 301 from the www host. Those count like any other request.

Each run rewrites every day the logs still cover except the oldest (its first
hours may already have rotated away) and today (not over yet); older days in
the file are kept as they are.

Usage: ktp-lan-traffic.py [--log PATH] [--out PATH] [--today YYYY-MM-DD]

A rotation during a read (a file vanished, or the live log was renamed) re-lists
and reads again; a file already read under another name is never read twice.
If the logs still move on the last attempt, a file that vanished is skipped
with a warning, and that run only adds days the output does not already hold;
a truncated .gz still exits 2.

Exit codes (scripts/README.md standard; the reason is printed):
  0  written
  1  the log was read but holds no line in the expected format
  2  could not look: no log file at all, or the output could not be written
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import sys
import tempfile
from collections import Counter, defaultdict

DEFAULT_LOG = "/var/log/nginx/dodworldseries.access.log"
DEFAULT_OUT = "/var/lib/lan-web/insights/daily.jsonl"
SITE_HOSTS = {"dodworldseries.com", "www.dodworldseries.com"}

# $time_iso8601 $remote_addr "$request_method $uri" $status $body_bytes_sent
# "$arg_src" "$lanweb_referer_host" "$http_user_agent" "$host"
LINE = re.compile(
    r'^(?P<time>\S+) (?P<addr>\S+) "(?P<method>[A-Z]+) (?P<path>[^"]*)" (?P<status>\d{3}) \S+ '
    r'"(?P<src>[^"]*)" "(?P<ref>[^"]*)" "(?P<ua>[^"]*)" "(?P<host>[^"]*)"\s*$')

SOURCE_TAGS = {"discord", "ktpleague", "steam", "twitch", "youtube", "reddit", "x"}

NOT_PAGES = ("/api/", "/auth/", "/steam/", "/static/", "/assets/", "/gallery/", "/demos/")
NOT_PAGE_EXACT = {"/health", "/login", "/logout", "/favicon.ico", "/robots.txt"}
TWO_LEVEL = {"/free-agents/me"}
SEGMENT = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")

BOT = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|embedly|curl|wget|"
                 r"python-requests|httpx|go-http-client|headless|monitor|uptime", re.I)
PHONE = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.I)

SEARCH = ("google.", "bing.com", "duckduckgo.com", "yahoo.", "yandex.", "ecosia.org",
          "search.brave.com", "baidu.com", "startpage.com")
REFERRER_HOSTS = {"ktpleague.gg": "ktpleague", "discord.com": "discord",
                  "discordapp.com": "discord", "steamcommunity.com": "steam",
                  "reddit.com": "reddit", "twitch.tv": "twitch", "youtube.com": "youtube",
                  "t.co": "x", "x.com": "x", "twitter.com": "x"}


def is_admin(path: str) -> bool:
    return path == "/admin" or path.startswith("/admin/")


def served_staff_page(method: str, path: str, status: int) -> bool:
    """lan-web gives a non-staff caller a 303 to /login only on GET, and every staff
    POST handler checks staff before it redirects, so these answers need a staff session."""
    if not is_admin(path):
        return False
    if method in ("GET", "HEAD"):
        return status in (200, 304)
    return method == "POST" and status == 303


def page_group(path: str) -> str | None:
    """The first path segment a page view is counted under, or None for a non-page."""
    if not path.startswith("/") or path in NOT_PAGE_EXACT or path.startswith(NOT_PAGES):
        return None
    if is_admin(path):
        return None
    last = path.rsplit("/", 1)[-1]
    if "." in last and not last.endswith(".html"):
        return None
    if path == "/" or path == "/index.html":
        return "/"
    trimmed = path.rstrip("/")
    if trimmed in TWO_LEVEL:
        return trimmed
    first = path.split("/", 2)[1]
    return "/" + first if SEGMENT.match(first) else "other"


def referrer_kind(host: str) -> str:
    host = host.lower().removeprefix("www.")
    if not host:
        return "direct"
    if host in SITE_HOSTS or "www." + host in SITE_HOSTS:
        return "internal"
    if any(s in host for s in SEARCH):
        return "search"
    for known, kind in REFERRER_HOSTS.items():
        if host == known or host.endswith("." + known):
            return kind
    return "other"


def source_tag(raw: str) -> str | None:
    raw = raw.strip().lower()
    if not raw or raw == "-":
        return None
    return raw if raw in SOURCE_TAGS else "other"


def log_files(base: str) -> list[str]:
    found = [p for p in [base] + sorted(glob.glob(base + ".*")) if os.path.isfile(p)]
    # Mid-compression both copies exist, and the .gz may still be partial.
    return [p for p in found if not (p.endswith(".gz") and p[:-3] in found)]


def file_id(path: str):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return st.st_dev, st.st_ino


def read_lines(path: str, seen: set):
    with open(path, "rb") as raw:
        # Identity of the file actually opened: a rename after listing hands us one already read.
        st = os.fstat(raw.fileno())
        if (st.st_dev, st.st_ino) in seen:
            return
        seen.add((st.st_dev, st.st_ino))
        if path.endswith(".gz"):
            fh = gzip.open(raw, "rt", encoding="utf-8", errors="replace")
        else:
            fh = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
        with fh:
            yield from fh


READ_ATTEMPTS = 3


def read_all(files: list[str], skip_vanished: bool):
    """-> (tally, skipped, (path, error) or None). FileNotFoundError means the listing went stale."""
    tally, skipped, seen = Tally(), [], set()
    for f in files:
        try:
            for line in read_lines(f, seen):
                tally.add(line)
        except FileNotFoundError as e:
            if not skip_vanished:
                return tally, skipped, (f, e)
            skipped.append(f)
        except (OSError, EOFError) as e:
            return tally, skipped, (f, e)
    return tally, skipped, None


class Tally:
    def __init__(self):
        self.key = secrets.token_bytes(32)
        self.visits = defaultdict(lambda: defaultdict(list))   # day -> visitor -> events
        self.phones = defaultdict(dict)                        # day -> visitor -> bool
        self.admin = defaultdict(set)                          # day -> visitors
        self.health = defaultdict(Counter)                     # day -> not_found / ...
        self.parsed = 0
        self.unparsed = 0

    def visitor(self, addr: str, ua: str) -> bytes:
        return hashlib.blake2b(f"{addr}\x00{ua}".encode(), key=self.key, digest_size=16).digest()

    def add(self, line: str) -> None:
        m = LINE.match(line)
        if not m:
            if line.strip():
                self.unparsed += 1
            return
        self.parsed += 1
        try:
            day = dt.datetime.fromisoformat(m["time"]).date().isoformat()
        except ValueError:
            self.unparsed += 1
            return
        ua, path, status = m["ua"], m["path"], int(m["status"])
        if BOT.search(ua) or not ua or ua == "-":
            self.health[day]["bot_requests"] += 1
            return
        who = self.visitor(m["addr"], ua)
        if served_staff_page(m["method"], path, status):
            self.admin[day].add(who)
            return
        self.visits[day][who].append((m["method"], path, status, m["src"], m["ref"]))
        self.phones[day][who] = bool(PHONE.search(ua))

    def days(self) -> dict:
        out = {}
        for day in sorted(set(self.visits) | set(self.health) | set(self.admin)):
            staff = self.admin.get(day, set())
            groups, sources, refs, devices = Counter(), Counter(), Counter(), Counter()
            views = not_found = errors = 0
            visitors = set()
            for who, events in self.visits.get(day, {}).items():
                if who in staff:
                    continue
                viewed = False
                for method, path, status, src, ref in events:
                    if method not in ("GET", "HEAD"):
                        continue
                    if status == 404:
                        not_found += 1
                    elif status >= 500:
                        errors += 1
                    tag = source_tag(src)
                    if tag and method == "GET":
                        sources[tag] += 1
                    group = page_group(path)
                    if method != "GET" or status not in (200, 304) or group is None:
                        continue
                    views += 1
                    viewed = True
                    groups[group] += 1
                    kind = referrer_kind(ref)
                    if kind != "internal":
                        refs[kind] += 1
                if viewed:
                    visitors.add(who)
                    devices["phone" if self.phones[day][who] else "desktop"] += 1
            out[day] = {"day": day, "visitors": len(visitors), "views": views,
                        "groups": dict(sorted(groups.items())),
                        "sources": dict(sorted(sources.items())),
                        "referrers": dict(sorted(refs.items())),
                        "devices": {"phone": devices["phone"], "desktop": devices["desktop"]},
                        "not_found": not_found, "server_errors": errors,
                        "bot_requests": self.health[day]["bot_requests"],
                        "staff_visitors": len(staff)}
        return out


def load_existing(path: str) -> dict:
    rows = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("day"), str):
                    rows[row["day"]] = row
    except FileNotFoundError:
        pass
    return rows


def merge(existing: dict, fresh: dict, today: str, partial: bool = False) -> dict:
    """Fresh counts replace stored ones, except for today and the oldest logged day.
    A partial read (a file skipped) only adds days: its counts may be short."""
    covered = sorted(d for d in fresh if d < today)
    merged = dict(existing)
    for i, day in enumerate(covered):
        if day in existing and (i == 0 or partial):
            continue
        merged[day] = fresh[day]
    return merged


def write(path: str, rows: dict) -> None:
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".daily.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            for day in sorted(rows):
                fh.write(json.dumps(rows[day], sort_keys=True) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--log", default=DEFAULT_LOG)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--today", default=None, help="YYYY-MM-DD; default the local date")
    a = ap.parse_args(argv)
    today = a.today or dt.date.today().isoformat()

    files: list[str] = []
    skipped: list[str] = []
    rotated = False
    for attempt in range(READ_ATTEMPTS):
        live = file_id(a.log)
        files = log_files(a.log)
        if not files:
            print(f"ktp-lan-traffic: no log at {a.log} (is the access_log line installed?)")
            return 2
        last = attempt == READ_ATTEMPTS - 1
        tally, skipped, failed = read_all(files, skip_vanished=last)
        rotated = failed is None and file_id(a.log) != live
        if failed is None and (not rotated or last):
            break
        if failed is None:
            continue
        path, err = failed
        moved = isinstance(err, FileNotFoundError) or (
            path.endswith(".gz") and isinstance(err, (EOFError, gzip.BadGzipFile)))
        if not moved or last:
            print(f"ktp-lan-traffic: could not read {path}: {err}")
            return 2
    for f in skipped:
        print(f"ktp-lan-traffic: WARNING: {f} was rotated away while being read; "
              "skipped, and no stored day is replaced this run")
    if rotated:
        print("ktp-lan-traffic: WARNING: the logs rotated during every read; "
              "no stored day is replaced this run")
    if not tally.parsed:
        print(f"ktp-lan-traffic: {len(files)} file(s), {tally.unparsed} line(s), "
              "none in the lanweb_insights format")
        return 1
    fresh = tally.days()
    rows = merge(load_existing(a.out), fresh, today, partial=bool(skipped) or rotated)
    try:
        write(a.out, rows)
    except OSError as e:
        print(f"ktp-lan-traffic: could not write {a.out}: {e}")
        return 2
    written = sorted(d for d in fresh if d < today)
    print(f"ktp-lan-traffic: {tally.parsed} line(s) from {len(files)} file(s); "
          f"{len(written)} day(s) counted, {len(rows)} in {a.out}; "
          f"{tally.unparsed} unparsed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
