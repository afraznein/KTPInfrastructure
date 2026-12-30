"""Sync publishable match reports + season aggregates to the website Supabase.

Runs on the data server after report_service.py (cron, same box). Reads the
latest publishable row per match from ktp_match_reports (migration 026),
sanitizes it with analytics_report_dto.sanitize_report (whitelist DTO, names only,
no ids), and inserts missing rows into the website's Supabase `ktp` schema via
PostgREST. Latest season aggregates run through the same forbidden-key
assertion before insert; a kind whose builder still emits ids fails the run
rather than publishing.

Stateless and idempotent: asks Supabase which (match_id, schema, revision)
rows exist, inserts only the missing ones. Nothing is updated or deleted.

Environment (operator-provisioned file, e.g. /etc/ktp/report-sync.env):
  KTP_SUPABASE_URL=https://<project>.supabase.co
  KTP_SUPABASE_SECRET_KEY=<service role secret; never the publishable key>
  KTP_SITE_REVALIDATE_SECRET=<INTERNAL_WARM_SECRET; optional, see revalidate_site()>

After a run that actually POSTs a new row to ktp.match_report, revalidate_site()
tells ktpleague.gg to drop its cache of the match-report pages. Without it a
synced report sits behind the site's cacheLife("hours") read until that cache
entry happens to turn over on its own -- up to about an hour. This step is
best-effort: it logs loudly and moves on rather than failing a run that already
committed rows.

Usage (from the KTPInfrastructure repo root):
  python3 -m scripts.report_sync --since 2026-09-13 [--dry-run]

--since is required, and only in-season reports are pushed: an official match
type (.ktp, .ktpOT) with a half on or after the floor. That is the scope
`report_service generate` discovers matches by, defined once in
scripts/report_scope.py, and it is what keeps a report written outside
generate's discovery (an explicit match id, a manual test run) off the website.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

from scripts.analytics_report_dto import assert_sanitized, sanitize_report
from scripts.player_alias import apply_aliases, fetch_alias_index
from scripts.report_scope import (
    IN_SCOPE, classify, match_scope_columns, print_held, print_unlinked)
from scripts.report_service import _os_user

DATABASE = "hlstatsx"
# Every kind here is name-keyed; database ids never cross to the website
# (2026-08-29 handover). Add a kind only after its builder emits names.
# head_to_head is deliberately absent: its pairs are still pid-keyed.
SYNCABLE_AGGREGATE_KINDS = {"map_profiles", "leaderboard_ktpr_v22",
                            # Distributions only: no names, no ids.
                            "stat_baselines", "stat_baselines_division",
                            "season_positional", "season_spatial",
                            # Per-player skill rating for the profile card
                            # (keep-the-prac #760). Aliases only, no ids --
                            # report_service.py import-mmr refuses a payload
                            # carrying identifiers.
                            "mmr_openskill",
                            # Where a season KTPR sits inside the player's
                            # division. Published names only, no ids; the
                            # same import refuses any other row field.
                            "ktpr_division_bands",
                            # How the ratings are computed: equations,
                            # variables, current per-map values. About
                            # nobody; the website shows it under Stats.
                            "rating_methodology"}

# Kept under PostgREST's default max-rows so a page is never server-truncated.
PAGE_SIZE = 500
# A server that ignores `offset` would otherwise page forever on one result.
MAX_PAGES = 4000

# The endpoint's body schema only accepts these four (searse/keep-the-prac
# src/app/api/internal/revalidate/route.ts); "match-reports" is a TAG name
# inside scopes.ts, not a POST-able scope. "ktp" is the narrowest of the four
# whose tag list carries MATCH_REPORTS_TAG.
REVALIDATE_SCOPE = "ktp"
REVALIDATE_TIMEOUT = 10

SINCE_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2}:\d{2})?")


def since_arg(value: str) -> str:
    if not SINCE_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(
            f"must be 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM:SS', got {value!r}")
    return value


def mysql(query: str) -> str:
    proc = subprocess.run(
        ["mysql", "--batch", "--raw", "--default-character-set=utf8mb4",
         f"--user={_os_user()}", DATABASE],
        input=query, capture_output=True, text=True, timeout=600,
        encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mysql rc={proc.returncode}: {proc.stderr[-800:]}")
    return proc.stdout


# Supabase's gateway 504s the odd read of an empty table; the next attempt answers.
READ_RETRY_DELAYS = (5, 15, 45)
RETRYABLE_STATUS = frozenset({500, 502, 503, 504})


def _send(url: str, method: str, data, headers: dict):
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def _transient(exc: Exception) -> bool:
    # HTTPError is a URLError, so the status check has to come first.
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in RETRYABLE_STATUS
    return isinstance(exc, (urllib.error.URLError, TimeoutError,
                            ConnectionError))


def supabase(path: str, method: str = "GET", body=None):
    url = os.environ["KTP_SUPABASE_URL"].rstrip("/") + path
    key = os.environ["KTP_SUPABASE_SECRET_KEY"]
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept-Profile": "ktp",
        "Content-Profile": "ktp",
        "Content-Type": "application/json",
    }
    data = json.dumps(body).encode("utf-8") if body is not None else None
    # Never a POST: a 504 does not say whether the insert committed, and the
    # next tick's read-then-diff is the safe retry.
    delays = READ_RETRY_DELAYS if method == "GET" else ()
    for attempt, delay in enumerate((*delays, None), 1):
        try:
            return _send(url, method, data, headers)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if delay is None or not _transient(exc):
                raise
            print(f"supabase {method} {path.partition('?')[0]}: {exc}; "
                  f"retry {attempt}/{len(delays)} in {delay}s",
                  file=sys.stderr)
            time.sleep(delay)


def supabase_all(path: str) -> list[dict]:
    """Every row at `path`, walked page by page.

    PostgREST truncates a response at its own max-rows and says so only in
    Content-Range, so an unpaged read silently returns a prefix — and a short
    prefix of the already-synced set re-POSTs rows that violate a unique key.
    Stop on an empty page, never on a short one: the cap is the server's, not
    ours, and a short page is what truncation looks like.
    """
    joiner = "&" if "?" in path else "?"
    rows: list[dict] = []
    offset = 0
    for _ in range(MAX_PAGES):
        page = supabase(f"{path}{joiner}offset={offset}&limit={PAGE_SIZE}")
        if not page:
            return rows
        rows.extend(page)
        offset += len(page)
    raise RuntimeError(f"{path}: still returning rows after {MAX_PAGES} pages")


def fixture_linked_match_ids() -> set[str]:
    """Game match ids the website has bound to a scheduled league fixture.

    `ktp.match_game_link` is written by keep-the-prac's correlation sweep,
    which scores roster overlap between a game match's two sides and the
    fixtures in a 24h window, auto-links above a confidence floor, and records
    a `queue_reason` on ktp.game_match when it declines. So an id missing here
    is a considered verdict with a reason attached, not an absence of data.

    Read through the embedded game_match, NOT by embedding match_game_link
    from game_match: that direction returned an empty array for rows a direct
    query showed as linked, which would read as "nothing is linked" and, with
    the gate on, withhold every report.
    """
    rows = supabase_all(
        "/rest/v1/match_game_link?select=game_match(game_match_id)")
    return {gm["game_match_id"] for row in rows
            if (gm := row.get("game_match")) and gm.get("game_match_id")}


def pending_reports(since: str, require_fixture_link: bool = True
                    ) -> list[tuple[str, int, int]]:
    """Latest publishable (match_id, schema_version, revision) per in-season
    match, minus rows Supabase already has."""
    out = mysql(
        "SELECT r.match_id, r.schema_version, r.revision, "
        f"{match_scope_columns('r')} FROM "
        "ktp_match_reports r JOIN (SELECT match_id, MAX(id) AS id "
        "FROM ktp_match_reports WHERE publishable = 1 GROUP BY match_id) "
        "latest ON latest.id = r.id"
    )
    rows = [f for ln in out.strip().splitlines()[1:]
            if (f := ln.split("\t")) and len(f) == 5]
    local, held = set(), {}
    for f in rows:
        verdict = classify(f[3], f[4], since)
        if verdict == IN_SCOPE:
            local.add((f[0], int(f[1]), int(f[2])))
        else:
            held[verdict] = held.get(verdict, 0) + 1
    print_held(held, since)

    # Second gate, and the one match_type cannot be: a report publishes only
    # if a real scheduled fixture correlates to it. Measured over the whole
    # published corpus on 2026-09-26 -- 19 distinct matches on the site, 18
    # linked, and the single unlinked one was 1790186507-NY1, the 12man that
    # should never have been there. Zero legitimate reports would have been
    # withheld.
    linked = fixture_linked_match_ids()
    unlinked = sorted({m for m, _, _ in local} - linked)
    print_unlinked(unlinked, require_fixture_link)
    if require_fixture_link and unlinked:
        local = {row for row in local if row[0] in linked}

    have = {(row["match_id"], row["report_schema_version"], row["revision"])
            for row in supabase_all(
                "/rest/v1/match_report"
                "?select=match_id,report_schema_version,revision")}
    return sorted(local - have)


def fetch_report(match_id: str, schema_version: int, revision: int) -> dict:
    hexed = match_id.encode("utf-8").hex()
    out = mysql(
        "SELECT report FROM ktp_match_reports WHERE match_id = "
        f"CONVERT(UNHEX('{hexed}') USING utf8mb4) "
        f"AND schema_version = {schema_version} AND revision = {revision}"
    )
    lines = out.splitlines()
    return json.loads(lines[1])


def sync_reports(dry_run: bool, since: str,
                 require_fixture_link: bool = True) -> int:
    todo = pending_reports(since, require_fixture_link)
    print(f"reports to sync: {len(todo)}")
    alias_index = fetch_alias_index(supabase_all) if todo else {}
    print(f"website aliases: {len(alias_index)} steam ids")
    for match_id, schema_version, revision in todo:
        report = fetch_report(match_id, schema_version, revision)
        # Publish the canonical website alias, not whatever name was typed
        # into the game that night. Unmatched players keep theirs.
        alias_stats = apply_aliases(report, alias_index)
        if alias_stats["unresolved"]:
            print(f"  {match_id}: {len(alias_stats['unresolved'])} of "
                  f"{alias_stats['roster']} players have no website account: "
                  + ", ".join(alias_stats["unresolved"]))
        if alias_stats["ambiguous_names"]:
            print(f"  {match_id}: name shared by two players, left as played: "
                  + ", ".join(alias_stats["ambiguous_names"]))
        dto = sanitize_report(report)
        canonical = json.dumps(dto, ensure_ascii=False, sort_keys=True)
        row = {
            "match_id": match_id,
            "report_schema_version": schema_version,
            "revision": revision,
            "contract_version": dto["contract_version"],
            "generated_at": dto["source"]["generated_at"],
            "map_name": dto["match"]["map_name"],
            "started_at": dto["match"]["started_at"],
            "payload_sha256": hashlib.sha256(
                canonical.encode("utf-8")).hexdigest(),
            "payload": dto,
        }
        if dry_run:
            print(f"  DRY {match_id} v{schema_version} r{revision}")
            continue
        supabase("/rest/v1/match_report", "POST", row)
        print(f"  synced {match_id} v{schema_version} r{revision}")
    return len(todo)


def season_for_floor(since: str) -> dict:
    """The ktp.season row whose window holds `since`, which every aggregate
    synced this run is stamped with.

    The aggregates are built from the same --since floor, so the floor names
    their season. Refuses on no match or several: a guessed season would
    file one season's numbers under another, and rows are never updated.
    """
    day = since[:10]
    seasons = supabase_all(
        "/rest/v1/season?select=id,number,starts_on,ended_on&order=number")
    hits = [s for s in seasons
            if s.get("starts_on") and s["starts_on"] <= day
            and (not s.get("ended_on") or day <= s["ended_on"])]
    if len(hits) != 1:
        found = ", ".join(str(s["number"]) for s in hits) or "none"
        raise RuntimeError(
            f"--since {since}: expected exactly one ktp.season whose "
            f"starts_on..ended_on holds it, found {found}; set the season's "
            "dates (or fix the unit's floor) before aggregates can sync")
    return hits[0]


def sync_aggregates(dry_run: bool, since: str) -> int:
    out = mysql(
        "SELECT a.kind, a.revision, a.generated_at, a.source_report_count, "
        "a.report_schema_version, a.payload_sha256, a.payload FROM "
        "ktp_web_season_aggregates a JOIN (SELECT kind, MAX(id) AS id "
        "FROM ktp_web_season_aggregates GROUP BY kind) latest "
        "ON latest.id = a.id"
    )
    lines = out.strip().splitlines()[1:]
    # Across every season on purpose: the MySQL source numbers revisions per
    # kind with no season, so a revision already published under the last
    # season must not be re-posted under the next one at rollover.
    have = {(row["kind"], row["revision"])
            for row in supabase_all(
                "/rest/v1/season_aggregate?select=kind,revision")}
    season = None
    synced = 0
    for ln in lines:
        (kind, revision, generated_at, source_count, schema_version,
         sha, payload) = ln.split("\t", 6)
        if kind not in SYNCABLE_AGGREGATE_KINDS:
            continue
        if (kind, int(revision)) in have:
            continue
        # Reports get this inside sanitize_report; aggregates are inserted as
        # built, so this is their only gate. Runs before the dry-run branch so
        # --dry-run cannot report an unpublishable aggregate as ready.
        body = json.loads(payload)
        try:
            assert_sanitized(body)
        except ValueError as exc:
            raise ValueError(f"aggregate {kind} r{revision}: {exc}") from exc
        if season is None:
            season = season_for_floor(since)
        if dry_run:
            print(f"  DRY aggregate {kind} r{revision} season {season['number']}")
            synced += 1
            continue
        supabase("/rest/v1/season_aggregate", "POST", {
            "season_id": season["id"],
            "kind": kind, "revision": int(revision),
            "generated_at": generated_at,
            "source_report_count": int(source_count),
            "report_schema_version": int(schema_version),
            "payload_sha256": sha,
            "payload": body,
        })
        print(f"  synced aggregate {kind} r{revision} season {season['number']}")
        synced += 1
    return synced


def _revalidate_transient(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))


def revalidate_site() -> None:
    """Tell ktpleague.gg its match-report cache is stale.

    Best-effort only -- by the time this runs, sync_reports() has already
    committed rows to Supabase, so a failure here must never fail the run
    (report_service.log alerting on a run this step killed would train
    everyone to ignore the alert). One retry, only for a transient failure;
    a bad secret (401) or a bad request (4xx) is not worth a second attempt.
    """
    secret = os.environ.get("KTP_SITE_REVALIDATE_SECRET")
    if not secret:
        print("KTP_SITE_REVALIDATE_SECRET is unset; skipping the site "
              "revalidate -- the synced report will wait for the site's "
              "own hourly cache refresh", file=sys.stderr)
        return
    url = os.environ.get("KTP_SITE", "https://ktpleague.gg") + "/api/internal/revalidate"
    body = json.dumps({"scope": REVALIDATE_SCOPE}).encode("utf-8")
    headers = {"content-type": "application/json",
               "x-internal-revalidate": secret}
    last_err: Exception | None = None
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(url, data=body, headers=headers,
                                         method="POST")
            with urllib.request.urlopen(req, timeout=REVALIDATE_TIMEOUT) as resp:
                resp.read()
            print(f"site revalidate: scope={REVALIDATE_SCOPE} ok "
                  f"(attempt {attempt})")
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_err = exc
            if attempt == 2 or not _revalidate_transient(exc):
                break
            print(f"site revalidate: transient error, retrying once: {exc}",
                  file=sys.stderr)
    # Never the secret value -- only the exception, which carries the URL and
    # HTTP status but not the header we sent.
    print(f"site revalidate FAILED, scope={REVALIDATE_SCOPE}: {last_err} -- "
          "the synced report will wait for the site's own hourly cache "
          "refresh", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    # Required with no default: a sync that forgot its floor would publish
    # every pre-season test and pracc report it can see.
    ap.add_argument("--since", type=since_arg, required=True,
                    help="season floor on the match's ktp_matches.start_time")
    # On by default: the failure it prevents is unrecoverable (report_sync
    # only ever inserts, so a wrongly-published report sits on the site until
    # someone deletes it by hand), and the failure it can cause is not (a
    # report publishes on the next run once the link lands). Off is for an
    # operator who has just seen it withhold something and needs the report
    # out tonight -- print_unlinked names what it dropped, so that decision is
    # made against a list, not a count.
    ap.add_argument("--no-require-fixture-link", dest="require_fixture_link",
                    action="store_false",
                    help="publish a report even if no scheduled fixture "
                         "correlates to it (see ktp.match_game_link)")
    args = ap.parse_args(argv)
    for var in ("KTP_SUPABASE_URL", "KTP_SUPABASE_SECRET_KEY"):
        if not os.environ.get(var):
            print(f"missing env {var}", file=sys.stderr)
            return 2
    n = sync_reports(args.dry_run, args.since, args.require_fixture_link)
    m = sync_aggregates(args.dry_run, args.since)
    print(f"done: {n} reports, {m} aggregates")
    # sync_reports() raises on any failed POST, so reaching here with n > 0
    # means every one of those rows actually committed to Supabase.
    if n and not args.dry_run:
        revalidate_site()
    return 0


if __name__ == "__main__":
    # Ubuntu's apport hook stats sys.argv[0], which is "-m" here, and buries the real traceback.
    sys.excepthook = sys.__excepthook__
    raise SystemExit(main())
