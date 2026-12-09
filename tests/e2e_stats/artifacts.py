"""Build + collect the artifact set a Lane B run tests.

## What "build" means here

Lane B tests a *branch*, so it needs the artifacts that branch produces, from
three repos at once:

| Artifact | Repo | Built? |
|---|---|---|
| `stats_logging.amxx` | KTPAMXX (+ the `.inc`) | compiled with amxxpc |
| `hlstats.pl` | KTPHLStatsX | no — Perl, copied |
| `ktp_schema.sql` + `migrate_*.sql` | KTPHLStatsX | no — copied |

Everything is extracted with `git show <ref>:<path>` rather than read from a
working tree. A working tree carries uncommitted edits, and "the tests passed"
must mean "the tests passed against this commit" or it is not a gate on
anything.

## The include-adjacency constraint

`stats_logging.sma` `#include`s `ktp_stats_capture.inc` by relative path, so the
two must land in the **same directory** before amxxpc runs. The production
Docker build hits this too — `build/plugins/Dockerfile` copies the stock
plugins as individual files, so `feat/stats-capture-include` had to add a
dedicated `COPY` line for the include. The deployment plan lists the mismatched
pair as a loud failure ("amxxpc fails: cannot read ktp_stats_capture.inc"), and
`stage()` reproduces the adjacency so it cannot happen here.

## Compile failures are fatal here, unlike in the Docker build

`build/plugins/Dockerfile`'s compile helper ends each invocation with
`|| echo "WARNING: $name may have had errors"`, so a broken plugin does not
fail the image build — it just does not produce a `.amxx`. That is survivable
for a build you inspect by hand, and useless for a test lane: the run would
proceed with a stale or absent plugin and report on whatever was already
staged. `compile_plugin()` raises.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath


class BuildError(RuntimeError):
    """A build or collection step failed. Always fatal — never degrade to
    'run anyway with whatever is on disk'."""


def assert_capture_manifest_grammar(plugin_inc: Path) -> None:
    """Refuse the bundle when the extracted producer outgrows this harness.

    Deliberately at collect time against the extracted `.inc`, because that file
    IS the producer at the amxx sha under test — nothing here can go stale behind
    KTPAMXX. Schema 26's `(sv_maxunlag "%.3f")` otherwise surfaced as a 10 s
    `current_manifest_missing` abort and three downstream scenario failures that
    named nothing about manifests, which is why it went 14 days undiagnosed on a
    lane that was already red for other reasons.
    """
    from tests.e2e_stats import manifest_contract
    from tests.e2e_stats.break_scenarios import _MANIFEST_RE

    source = plugin_inc.read_text(encoding="utf-8", errors="replace")
    try:
        manifest_contract.assert_reader_accepts(
            source, _MANIFEST_RE, reader_name="break_scenarios._MANIFEST_RE")
    except manifest_contract.ManifestContractError as exc:
        raise BuildError(f"capture manifest grammar drift: {exc}") from exc


def assert_capture_event_types_registered(plugin_inc: Path) -> None:
    """Refuse the bundle when the producer emits a stream the daemon never heard of.

    The grammar check above sees `capabilities` as a format SPEC and never as a
    set, so it is blind to this. An unregistered type fails `capture_health` for
    every half of every match -- `move` and `aim_vis` each did exactly that over
    a stream that was working, and each was patched by hand afterwards rather
    than caught. Same collect-time placement and same reason: the extracted
    `.inc` IS the producer at the amxx sha under test.
    """
    from scripts.match_analytics import (
        CAPTURE_EVENT_TYPES, CAPTURE_EVENT_TYPES_OPTIONAL)
    from tests.e2e_stats import manifest_contract

    source = plugin_inc.read_text(encoding="utf-8", errors="replace")
    try:
        manifest_contract.assert_event_types_registered(
            source, CAPTURE_EVENT_TYPES, CAPTURE_EVENT_TYPES_OPTIONAL,
            registry_name="match_analytics.CAPTURE_EVENT_TYPES")
    except manifest_contract.ManifestContractError as exc:
        raise BuildError(f"capture event-type registration drift: {exc}") from exc


REQUIRED_BUNDLE_REPOSITORIES = frozenset(
    {"infrastructure", "matchhandler", "amxx", "hlstatsx"}
)
_FULL_GITHUB_SHA = re.compile(r"^[0-9a-f]{40}$")
_FULL_SHA256 = re.compile(r"^[0-9a-f]{64}$")

REQUIRED_AMXX_GAMEDATA = (
    "common.games/master.games.txt",
    "common.games/functions.engine.txt",
    "common.games/globalvars.engine.txt",
    "common.games/gamerules.games/master.games.txt",
    "common.games/gamerules.games/dod/offsets-cdodteamplay.txt",
)


DEFAULT_SCHEMA_FILES = (
    "sql/ktp_schema.sql",
    "sql/migrate_005_frag_context_columns.sql",
    "sql/migrate_006_damage_ledger.sql",
    "sql/migrate_007_break_context.sql",
    "sql/migrate_008_position_samples.sql",
    "sql/migrate_009_disable_connect_announcements.sql",
    "sql/migrate_010_flag_captures.sql",
    "sql/migrate_011_match_player_identity_width.sql",
    "sql/migrate_012_frag_context_correlation.sql",
    "sql/migrate_013_ktp_table_collation.sql",
    "sql/migrate_014_match_type_retention.sql",
    "sql/migrate_015_flag_state_events.sql",
    "sql/migrate_016_life_events.sql",
    "sql/migrate_017_capture_clocks_and_assists.sql",
    "sql/migrate_018_break_context_correlation.sql",
    "sql/migrate_019_clear_uncertified_frag_context.sql",
    "sql/migrate_020_frag_context_certified.sql",
    "sql/migrate_021_capture_observability.sql",
    "sql/migrate_022_objective_attempts_grenade_entities.sql",
    "sql/migrate_023_headshot_observed_provenance.sql",
    "sql/migrate_024_team_membership_intervals.sql",
    "sql/migrate_025_position_state_map_revision.sql",
    "sql/migrate_027_shot_events.sql",
    # 028 is load-bearing for 027, not optional: it adds a UNIQUE index over
    # server_id, match_id, half and producer_sequence that the daemon's
    # `INSERT ... ON DUPLICATE KEY UPDATE id=id` relies on. Without the index the
    # upsert has no key to collide with and silently degrades to a plain INSERT,
    # so a lane running 027 alone exercises the dedup path as a no-op and reports
    # clean whether or not it works.
    "sql/migrate_028_shot_events_dedup.sql",
    "sql/migrate_029_shot_target_state.sql",
    "sql/migrate_030_shot_target_player.sql",
    "sql/migrate_031_shot_shooter_stance.sql",
    "sql/migrate_032_wave1_additive_fields.sql",
    "sql/migrate_033_wave2_streams.sql",
    "sql/migrate_034_grenade_throw_events.sql",
    "sql/migrate_035_capture_health_repaired.sql",
    "sql/migrate_036_hitreg_quality.sql",
    # The daemon INSERTs into ktp_move_census, so a lane without the table
    # exercises the handler as a no-op and reports clean either way.
    "sql/migrate_038_move_census.sql",
    # The daemon's score INSERT names ktp_score_events.round_time_left, so a
    # lane without it fails every score row.
    "sql/migrate_039_score_round_time_left.sql",
    # The daemon's flag-capture INSERT does not name either new column, so
    # applying it here proves that INSERT still lands.
    "sql/migrate_040_flag_captures_provenance.sql",
    # The schema-26 daemon names hitgroup/rw_* in every shot INSERT and
    # sv_maxunlag in every manifest INSERT, so a lane without it fails both.
    "sql/migrate_041_shot_hitgroup_rewind.sql",
    # The daemon INSERTs into ktp_aim_vis, so a lane without the table
    # exercises the handler as a no-op and reports clean either way.
    "sql/migrate_042_aim_vis.sql",
    # Index only; nothing the daemon writes depends on it. Applied so the lane
    # runs analytics against the plan production will have.
    "sql/migrate_043_position_samples_time_index.sql",
    # The reject-reason daemon names rejection_reasons in every
    # ktp_capture_health INSERT, so a lane without the column fails every health
    # row -- and a health row is what every capture assertion reads.
    "sql/migrate_044_capture_health_rejection_reasons.sql",
    # Seeds the 27 voice-menu commands as generic actions. Nothing the daemon
    # writes depends on it; without the rows a `triggered "voice_*"` line is
    # parsed and silently discarded, which is what the voice check reads.
    "sql/migrate_045_voice_command_actions.sql",
    # The 1.29.0 producer appends two move-census
    # histograms and the paired daemon (KTPHLStatsX#168) names both columns in
    # its INSERT, so a lane without them fails every move-census row.
    "sql/migrate_046_move_census_step_stance.sql",
    # The 1.31.0 producer appends air_ms_standing and the paired daemon
    # (KTPHLStatsX, migration 047) names it in the move-census INSERT.
    "sql/migrate_047_move_census_air_standing.sql",
    # Seeds the 16 hand signals as generic actions, the voice-command family's twin (045).
    "sql/migrate_048_hand_signal_actions.sql",
    # The 27 voice-MENU picks as their own family (voicemenu_*), so bound vs menu stays a dimension.
    "sql/migrate_049_voice_menu_actions.sql",
    # ktp_shot_events.tgt_shift: how far the shooter's rewind moved the victim (stats_logging 1.34.0).
    "sql/migrate_050_shot_rewind_shift.sql",
    # own_weapon_kill, a player-vs-player action like 003's assist (stats_logging 1.35.0).
    "sql/migrate_051_own_weapon_kill_action.sql",
    # ktp_shot_miss_events: the ray of a shot that hit nobody, which the shot
    # line had no room for (stats_logging 1.37.0, capability-gated).
    "sql/migrate_052_shot_miss_events.sql",
    # ktp_move_census.census_flags: a quality label on rows an earlier producer
    # left without their terminal window, so a consumer can exclude them by
    # predicate instead of discarding the era.
    "sql/migrate_053_move_census_prefix_label.sql",
    # Causal parent links on frags and assists: which life-end a frag closed, and
    # which frag an assist fed. NULL means no parent -- 0 already means untracked.
    "sql/migrate_054_causal_parent_links.sql",
    # Unique producer-sequence key on ktp_damage_events, so a retried damage insert is a no-op.
    "sql/migrate_055_damage_events_dedup.sql",
    # ktp_matches.end_status: why a match ended (completed, cancelled, abandoned...).
    "sql/migrate_056_match_end_status.sql",
    # ktp_capout_recoveries: the record of a final score KTPScoreTracker changed at timelimit.
    "sql/migrate_057_capout_recoveries.sql",
    # ktp_shot_events.frame_gap: how late the server frame that ran the shot was (stats_logging 1.40.0).
    "sql/migrate_058_shot_frame_gap.sql",
)

DEFAULT_SEED_FILES = (
    "sql/migrate_003_assist_action.sql",
    "sql/migrate_004_cap_break_action.sql",
)

# Carried by KTPHLStatsX but never applied here; any other unlisted migration fails the build.
NOT_APPLIED_MIGRATIONS = {
    "sql/migrate_002_half_damage_score.sql": "its columns are already in ktp_schema.sql",
    "sql/migrate_026_match_reports.sql": "report-store tables the daemon never writes",
    "sql/migrate_037_matches_half_not_null.sql": "ktp_schema.sql already declares half NOT NULL",
}

# Both workflow schema blocks expand this file, so DEFAULT_SCHEMA_FILES stays the only list.
SCHEMA_MIGRATIONS_LIST = "schema-migrations.txt"

_MIGRATION_PATH = re.compile(r"^sql/migrate_[^/]*\.sql$")


def committed_migrations(repo: Path, ref: str) -> frozenset[str]:
    """Every `sql/migrate_*.sql` in the commit's tree."""
    r = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "--name-only", ref, "--", "sql/"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise BuildError(f"cannot list sql/ at {ref} in {repo}:\n{r.stderr.strip()}")
    return frozenset(p for p in r.stdout.splitlines() if _MIGRATION_PATH.match(p))


def plan_schema_files(
    schema_files: tuple[str, ...],
    carried: frozenset[str],
    *,
    registered: tuple[str, ...],
) -> tuple[list[str], list[str]]:
    """Split `schema_files` into (apply, skip) for a daemon commit carrying `carried`.

    Only migrations newer than the commit are skipped. A gap, or a carried
    migration with no apply position, is a build error.
    """
    unregistered = sorted(carried - set(registered))
    if unregistered:
        raise BuildError(
            "daemon ref carries " + ", ".join(unregistered) + ", which Lane B has "
            "no apply position for: add it to DEFAULT_SCHEMA_FILES, or to "
            "NOT_APPLIED_MIGRATIONS with the reason it is not applied")
    apply: list[str] = []
    skip: list[str] = []
    for rel in schema_files:
        is_migration = bool(_MIGRATION_PATH.match(rel))
        if is_migration and rel not in carried:
            skip.append(rel)
        elif is_migration and skip:
            raise BuildError(
                f"daemon ref carries {rel} but not {skip[0]}, which applies "
                "before it; Lane B only skips migrations newer than the ref")
        else:
            apply.append(rel)
    return apply, skip

def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise BuildError(f"git {' '.join(args)} in {repo} failed:\n{r.stderr.strip()}")
    return r.stdout


def resolve_ref(repo: Path, ref: str) -> str:
    """Full SHA for `ref`. Recorded in the manifest so a result can be traced
    back to exact commits rather than to a branch name that has since moved."""
    return _git(repo, "rev-parse", ref).strip()


def _validated_sha(value: str, *, label: str) -> str:
    sha = str(value).strip().lower()
    if not _FULL_GITHUB_SHA.fullmatch(sha):
        raise BuildError(
            f"{label} must be a resolved 40-character Git commit SHA, got {value!r}"
        )
    return sha


def record_bundle_provenance(
    manifest_path: Path,
    repositories: dict[str, dict[str, str]],
    *,
    workflow_context: dict[str, str] | None = None,
) -> dict:
    """Add the four-repository immutable bundle identity to a manifest.

    The artifact collector predates the cross-repository bundle and owns only
    the AMXX and daemon sources.  Infrastructure and MatchHandler are consumed
    directly from Actions checkouts, so the workflow records their checked-out
    ``HEAD`` values here after all four checkouts have completed.  Requiring the
    complete set prevents a report that looks exact while silently omitting one
    of the runtime inputs.
    """
    manifest_path = Path(manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BuildError(f"cannot read artifact manifest {manifest_path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise BuildError(f"artifact manifest {manifest_path} is not a JSON object")

    supplied = set(repositories)
    if supplied != REQUIRED_BUNDLE_REPOSITORIES:
        missing = sorted(REQUIRED_BUNDLE_REPOSITORIES - supplied)
        extra = sorted(supplied - REQUIRED_BUNDLE_REPOSITORIES)
        raise BuildError(
            "bundle provenance must contain exactly infrastructure, "
            f"matchhandler, amxx, and hlstatsx (missing={missing}, extra={extra})"
        )

    normalized: dict[str, dict[str, str]] = {}
    for name in sorted(REQUIRED_BUNDLE_REPOSITORIES):
        item = repositories[name]
        repository = str(item.get("repository", "")).strip()
        requested_ref = str(item.get("requested_ref", "")).strip()
        if not repository or not requested_ref:
            raise BuildError(
                f"bundle provenance for {name} needs repository and requested_ref"
            )
        normalized[name] = {
            "repository": repository,
            "requested_ref": requested_ref,
            "sha": _validated_sha(item.get("sha", ""), label=name),
        }

    # The artifact builder already resolved these two inputs independently.
    # Refuse to overwrite the manifest with a contradictory post-hoc claim.
    legacy = manifest.get("provenance") or {}
    for old_name, bundle_name in (("amxx", "amxx"), ("daemon", "hlstatsx")):
        old_sha = (legacy.get(old_name) or {}).get("sha")
        if old_sha and str(old_sha).lower() != normalized[bundle_name]["sha"]:
            raise BuildError(
                f"{bundle_name} checkout is {normalized[bundle_name]['sha']} but "
                f"the collected artifact came from {old_sha}"
            )

    context = dict(workflow_context or {})
    if context.get("event_sha"):
        context["event_sha"] = _validated_sha(
            context["event_sha"], label="workflow event_sha"
        )
    bundle = {"repositories": normalized, "workflow": context}
    manifest.setdefault("provenance", {})["bundle"] = bundle
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return bundle


def load_bundle_provenance(manifest_path: Path) -> dict:
    """Read and validate a complete immutable bundle from a saved manifest."""
    manifest_path = Path(manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        bundle = manifest["provenance"]["bundle"]
        repositories = bundle["repositories"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BuildError(
            f"artifact manifest {manifest_path} has no valid bundle provenance: {exc}"
        ) from exc

    if set(repositories) != REQUIRED_BUNDLE_REPOSITORIES:
        raise BuildError(
            f"artifact manifest {manifest_path} does not identify all four repositories"
        )
    for name, item in repositories.items():
        _validated_sha(item.get("sha", ""), label=name)
        if not item.get("repository") or not item.get("requested_ref"):
            raise BuildError(f"artifact manifest has incomplete {name} provenance")
    return bundle


def load_gamedata_provenance(manifest_path: Path) -> dict:
    """Read the exact KTPAMXX gamedata identity from an artifact manifest."""
    manifest_path = Path(manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        evidence = manifest["provenance"]["amxx"]["gamedata"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BuildError(
            f"artifact manifest {manifest_path} has no AMXX gamedata provenance: "
            f"{exc}"
        ) from exc
    if not isinstance(evidence, dict):
        raise BuildError("AMXX gamedata provenance is not an object")
    tree_sha = str(evidence.get("tree_sha256", "")).lower()
    staged_sha = str(evidence.get("staged_tree_sha256", tree_sha)).lower()
    if not _FULL_SHA256.fullmatch(tree_sha) or staged_sha != tree_sha:
        raise BuildError("AMXX gamedata provenance has an invalid tree SHA-256")
    try:
        file_count = int(evidence.get("file_count", 0))
        directory_count = int(evidence.get("directory_count", 0))
        byte_count = int(evidence.get("bytes", 0))
    except (TypeError, ValueError) as exc:
        raise BuildError("AMXX gamedata provenance has invalid counts") from exc
    if file_count <= 0 or directory_count < 0 or byte_count <= 0:
        raise BuildError("AMXX gamedata provenance has empty/invalid counts")
    files = evidence.get("files")
    directories = evidence.get("directories")
    if not isinstance(files, list) or len(files) != file_count:
        raise BuildError("AMXX gamedata provenance has an incomplete file manifest")
    if not isinstance(directories, list) or len(directories) != directory_count:
        raise BuildError("AMXX gamedata provenance has an incomplete directory manifest")

    entries: dict[str, tuple[str, int | None, str | None]] = {}
    total_bytes = 0
    for path in directories:
        path = str(path)
        if not _safe_manifest_relpath(path) or path in entries:
            raise BuildError(f"invalid/duplicate AMXX gamedata directory: {path!r}")
        entries[path] = ("D", None, None)
    for item in files:
        if not isinstance(item, dict):
            raise BuildError("AMXX gamedata file manifest entry is not an object")
        path = str(item.get("path", ""))
        sha = str(item.get("sha256", "")).lower()
        try:
            size = int(item.get("bytes", -1))
        except (TypeError, ValueError) as exc:
            raise BuildError(f"invalid byte count for gamedata file {path!r}") from exc
        if (not _safe_manifest_relpath(path) or path in entries or size < 0
                or not _FULL_SHA256.fullmatch(sha)):
            raise BuildError(f"invalid/duplicate AMXX gamedata file: {path!r}")
        entries[path] = ("F", size, sha)
        total_bytes += size
    if total_bytes != byte_count:
        raise BuildError(
            f"AMXX gamedata byte total is {byte_count}, file manifest sums to "
            f"{total_bytes}"
        )

    digest = hashlib.sha256()
    for path, (kind, size, sha) in sorted(entries.items()):
        if kind == "D":
            digest.update(b"D\0" + path.encode("utf-8") + b"\n")
        else:
            digest.update(
                b"F\0" + path.encode("utf-8") + b"\0"
                + str(size).encode("ascii") + b"\0"
                + str(sha).encode("ascii") + b"\n"
            )
    if digest.hexdigest() != tree_sha:
        raise BuildError("AMXX gamedata file manifest does not match its tree SHA-256")

    paths = {str(item["path"]) for item in files}
    missing = sorted(set(REQUIRED_AMXX_GAMEDATA) - paths)
    if missing:
        raise BuildError(
            "AMXX gamedata provenance omits required files: " + ", ".join(missing)
        )
    return evidence


def validate_gamedata_bundle_source(bundle: dict, gamedata: dict) -> None:
    """Bind the tree's source label to the bundle's resolved AMXX commit."""
    try:
        amxx_sha = _validated_sha(
            bundle["repositories"]["amxx"]["sha"], label="amxx"
        )
    except (KeyError, TypeError) as exc:
        raise BuildError("bundle has no resolved AMXX commit") from exc
    expected = f"{amxx_sha}:gamedata"
    if gamedata.get("source") != expected:
        raise BuildError(
            f"AMXX gamedata source is {gamedata.get('source')!r}, expected "
            f"{expected!r} from bundle provenance"
        )


def _safe_manifest_relpath(value: str) -> bool:
    if (not value or "\\" in value or ":" in value or value.startswith("/")
            or "//" in value):
        return False
    parts = value.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def render_bundle_provenance_markdown(bundle: dict) -> str:
    """Render full (not abbreviated) SHAs for the run summary artifact."""
    rows = [
        "## Exact bundle provenance",
        "",
        "| Component | Repository | Requested ref | Resolved commit |",
        "|---|---|---|---|",
    ]
    for name in ("infrastructure", "matchhandler", "amxx", "hlstatsx"):
        item = bundle["repositories"][name]
        rows.append(
            f"| {name} | `{item['repository']}` | `{item['requested_ref']}` "
            f"| `{item['sha']}` |"
        )
    workflow = bundle.get("workflow") or {}
    if workflow:
        rows += ["", "Workflow context:"]
        for key in ("workflow_ref", "event_sha", "run_url"):
            if workflow.get(key):
                rows.append(f"- {key}: `{workflow[key]}`")
    return "\n".join(rows) + "\n"


def extract(repo: Path, ref: str, rel_path: str, dest: Path) -> Path:
    """`git show <ref>:<rel_path>` → dest. Binary-safe, no working-tree read."""
    r = subprocess.run(
        ["git", "-C", str(repo), "show", f"{ref}:{rel_path}"],
        capture_output=True,
    )
    if r.returncode != 0:
        raise BuildError(
            f"{rel_path} not found at {ref} in {repo}:\n"
            f"{r.stderr.decode('utf-8', 'replace').strip()}"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.stdout)
    return dest


def extract_tree(repo: Path, ref: str, rel_root: str, dest: Path) -> Path:
    """Extract one committed Git tree without consulting the working tree.

    Archive members are materialised manually. Symlinks, hardlinks, devices,
    and paths outside ``rel_root`` are fatal: gamedata provenance must never
    certify bytes reached through an undeclared filesystem object.
    """
    rel_root = PurePosixPath(rel_root).as_posix().strip("/")
    if not rel_root or rel_root in (".", ".."):
        raise BuildError(f"invalid committed tree path: {rel_root!r}")
    r = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", ref, rel_root],
        capture_output=True,
    )
    if r.returncode != 0:
        raise BuildError(
            f"{rel_root} not found at {ref} in {repo}:\n"
            f"{r.stderr.decode('utf-8', 'replace').strip()}"
        )

    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    prefix = PurePosixPath(rel_root)
    try:
        archive = tarfile.open(fileobj=io.BytesIO(r.stdout), mode="r:")
        with archive:
            for member in archive:
                if "\\" in member.name:
                    raise BuildError(
                        f"backslash path in committed {rel_root}: {member.name!r}"
                    )
                archived = PurePosixPath(member.name)
                try:
                    relative = archived.relative_to(prefix)
                except ValueError as exc:
                    raise BuildError(
                        f"git archive escaped {rel_root}: {member.name!r}"
                    ) from exc
                if not relative.parts:
                    continue
                if any(part in ("", ".", "..") or ":" in part
                       for part in relative.parts):
                    raise BuildError(
                        f"unsafe path in committed {rel_root}: {member.name!r}"
                    )
                target = dest.joinpath(*relative.parts)
                resolved_target = target.resolve(strict=False)
                resolved_dest = dest.resolve()
                if (resolved_target != resolved_dest
                        and resolved_dest not in resolved_target.parents):
                    raise BuildError(
                        f"archive target escaped destination: {member.name!r}"
                    )
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    source = archive.extractfile(member)
                    if source is None:
                        raise BuildError(
                            f"cannot read committed file {member.name!r}"
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read())
                else:
                    raise BuildError(
                        f"unsupported entry in committed {rel_root}: "
                        f"{member.name!r} type={member.type!r}"
                    )
    except tarfile.TarError as exc:
        raise BuildError(f"invalid git archive for {ref}:{rel_root}: {exc}") from exc
    return dest


def directory_tree_provenance(root: Path) -> dict:
    """Path- and byte-sensitive SHA-256 manifest for a real directory tree."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise BuildError(f"tree provenance needs a real directory: {root}")

    digest = hashlib.sha256()
    files: list[dict] = []
    directories: list[str] = []
    total_bytes = 0
    for entry in sorted(root.rglob("*"),
                        key=lambda p: p.relative_to(root).as_posix()):
        rel = entry.relative_to(root).as_posix()
        if entry.is_symlink():
            raise BuildError(f"tree contains a symlink: {rel}")
        if entry.is_dir():
            directories.append(rel)
            digest.update(b"D\0" + rel.encode("utf-8") + b"\n")
            continue
        if not entry.is_file():
            raise BuildError(f"tree contains a non-regular entry: {rel}")
        body = entry.read_bytes()
        file_sha = hashlib.sha256(body).hexdigest()
        size = len(body)
        total_bytes += size
        files.append({"path": rel, "bytes": size, "sha256": file_sha})
        digest.update(
            b"F\0" + rel.encode("utf-8") + b"\0"
            + str(size).encode("ascii") + b"\0"
            + file_sha.encode("ascii") + b"\n"
        )
    if not files:
        raise BuildError(f"tree is empty: {root}")
    return {
        "tree_sha256": digest.hexdigest(),
        "file_count": len(files),
        "directory_count": len(directories),
        "bytes": total_bytes,
        "files": files,
        "directories": directories,
    }


@dataclass
class ArtifactSet:
    """Everything one Lane B run needs, plus provenance for all of it."""

    build_dir: Path
    plugin_amxx: Path | None = None
    plugin_sma: Path | None = None
    plugin_inc: Path | None = None
    gamedata_dir: Path | None = None
    hlstats_pl: Path | None = None
    schema_sql: list[Path] = field(default_factory=list)
    seed_sql: list[Path] = field(default_factory=list)
    provenance: dict = field(default_factory=dict)

    # -- collection --------------------------------------------------------

    @classmethod
    def collect(
        cls,
        build_dir: Path,
        *,
        amxx_repo: Path,
        amxx_ref: str,
        daemon_repo: Path,
        daemon_ref: str,
        include_plugin: bool = True,
        schema_files: tuple[str, ...] = DEFAULT_SCHEMA_FILES,
        seed_files: tuple[str, ...] = DEFAULT_SEED_FILES,
    ) -> "ArtifactSet":
        """Pull every source artifact out of the two repos at the given refs.

        Does NOT compile — call `compile_plugin()` after, or supply a prebuilt
        `.amxx` via `use_prebuilt_plugin()`.
        """
        build_dir = Path(build_dir)
        build_dir.mkdir(parents=True, exist_ok=True)
        inst = cls(build_dir=build_dir)

        amxx_sha = resolve_ref(amxx_repo, amxx_ref) if include_plugin else None
        daemon_sha = resolve_ref(daemon_repo, daemon_ref)

        # Plugin sources land in ONE directory — see the include-adjacency
        # note in the module docstring.
        gamedata_provenance = None
        if include_plugin:
            src = build_dir / "plugin-src"
            inst.plugin_sma = extract(
                amxx_repo, amxx_sha, "plugins/dod/stats_logging.sma", src / "stats_logging.sma")
            inst.plugin_inc = extract(
                amxx_repo, amxx_sha, "plugins/dod/ktp_stats_capture.inc",
                src / "ktp_stats_capture.inc")
            assert_capture_manifest_grammar(inst.plugin_inc)
            assert_capture_event_types_registered(inst.plugin_inc)
            inst.gamedata_dir = extract_tree(
                amxx_repo, amxx_sha, "gamedata", build_dir / "gamedata")
            missing_gamedata = [
                rel for rel in REQUIRED_AMXX_GAMEDATA
                if not (inst.gamedata_dir / rel).is_file()
            ]
            if missing_gamedata:
                raise BuildError(
                    "committed KTPAMXX gamedata is incomplete: missing "
                    + ", ".join(missing_gamedata)
                )
            gamedata_provenance = {
                "source": f"{amxx_sha}:gamedata",
                "destination": "dod/addons/ktpamx/data/gamedata",
                **directory_tree_provenance(inst.gamedata_dir),
            }
            gamedata_provenance["staged_tree_sha256"] = (
                gamedata_provenance["tree_sha256"]
            )

        inst.hlstats_pl = extract(
            daemon_repo, daemon_sha, "scripts/hlstats.pl", build_dir / "hlstats.pl")

        applied, skipped = plan_schema_files(
            tuple(schema_files),
            committed_migrations(daemon_repo, daemon_sha),
            registered=(*DEFAULT_SCHEMA_FILES, *DEFAULT_SEED_FILES,
                        *NOT_APPLIED_MIGRATIONS, *schema_files, *seed_files),
        )
        for rel in skipped:
            print(f"::warning title=Lane B schema::skipped {rel}: KTPHLStatsX "
                  f"{daemon_sha[:12]} does not carry it", flush=True)
        for rel in applied:
            inst.schema_sql.append(
                extract(daemon_repo, daemon_sha, rel, build_dir / "sql" / Path(rel).name))
        # The runner's canonical argument is `base-schema.sql`; retain the
        # SQL copy too so manifests continue to fingerprint every migration.
        shutil.copyfile(inst.schema_sql[0], build_dir / "base-schema.sql")
        for rel in seed_files:
            inst.seed_sql.append(
                extract(daemon_repo, daemon_sha, rel, build_dir / "sql" / Path(rel).name))
        (build_dir / SCHEMA_MIGRATIONS_LIST).write_text(
            "".join(f"{p}\n" for p in inst.schema_sql if p.name.startswith("migrate_")),
            encoding="utf-8")

        inst.provenance = {
            "amxx": {"repo": str(amxx_repo), "ref": amxx_ref, "sha": amxx_sha,
                     "gamedata": gamedata_provenance},
            "daemon": {"repo": str(daemon_repo), "ref": daemon_ref, "sha": daemon_sha,
                       "schema_applied": applied, "schema_skipped": skipped},
        }
        return inst

    # -- compiling ---------------------------------------------------------

    def compile_plugin(
        self,
        *,
        amxxpc: Path,
        include_dir: Path,
        defines: tuple[str, ...] = (),
        timeout: float = 180.0,
    ) -> Path:
        """Compile stats_logging.sma → .amxx with amxxpc.

        `include_dir` is KTPAMXX's `plugins/include` — the KTP fork's, not
        stock AMXX 1.10's. The production build compiles these stock plugins
        against the fork's includes for exactly this reason, so using upstream
        includes here would test a plugin nobody ships.
        """
        if self.plugin_sma is None:
            raise BuildError("no plugin source collected; call collect() first")
        amxxpc = Path(amxxpc)
        include_dir = Path(include_dir)
        if not amxxpc.is_file():
            raise BuildError(f"amxxpc not found at {amxxpc}")
        if not include_dir.is_dir():
            raise BuildError(f"include dir not found at {include_dir}")

        out = self.build_dir / "stats_logging.amxx"
        src_dir = self.plugin_sma.parent

        # CRLF: these repos are CRLF in the working tree, and the Docker build
        # normalises before amxxpc (`sed "s/\r$//"`). Do the same so a compile
        # difference can never be a line-ending difference.
        #
        # Unconditional on purpose: what `git show` emits depends on the repo's
        # core.autocrlf and .gitattributes, so an extracted file can be LF even
        # though the working tree is CRLF. Guarding this on "looks like CRLF"
        # would just add a branch that is sometimes wrong.
        body = self.plugin_sma.read_bytes().replace(b"\r\n", b"\n")
        norm = src_dir / "stats_logging.sma"
        norm.write_bytes(body)
        inc = self.plugin_inc
        if inc is not None:
            inc.write_bytes(inc.read_bytes().replace(b"\r\n", b"\n"))

        # amxxpc must run FROM ITS OWN DIRECTORY. It dlopen()s `amxxpc32.so` by
        # bare name, so the loader searches the CWD — run it from anywhere else
        # and it dies with "compiler failed to instantiate: amxxpc32.so: cannot
        # open shared object file". Both existing build paths already do this:
        # build/plugins/Dockerfile does `cd /compiler && ./amxxpc`, and
        # smoke-callable.yml does `cd .../scripting && ./amxxpc /work/<src>`.
        # Hence the absolute source path and the relative `./amxxpc`.
        # The 32-bit compiler cannot reliably open Windows bind-mounted paths.
        # Stage both relative includes and the fork include tree in its native
        # Linux filesystem, then copy the produced artifact back to the bundle.
        with tempfile.TemporaryDirectory(prefix="ktp-amxxpc-") as temp:
            stage = Path(temp)
            staged_sma = stage / norm.name
            staged_inc = stage / "ktp_stats_capture.inc"
            staged_include = stage / "include"
            staged_out = stage / out.name
            shutil.copy2(norm, staged_sma)
            if inc is not None:
                shutil.copy2(inc, staged_inc)
            shutil.copytree(include_dir, staged_include)
            argv = [f"./{amxxpc.name}", str(staged_sma),
                    f"-i{staged_include}", f"-i{stage}", f"-o{staged_out}", *defines]
            r = subprocess.run(
                argv,
                cwd=str(amxxpc.parent), capture_output=True, text=True, timeout=timeout,
            )
            if r.returncode == 0 and staged_out.is_file():
                shutil.copy2(staged_out, out)
        combined = (r.stdout or "") + (r.stderr or "")
        # amxxpc exits 0 on warnings, non-zero on errors — but it has also been
        # known to exit 0 having written nothing, so check the file too.
        if r.returncode != 0 or not out.is_file():
            raise BuildError(
                f"amxxpc failed (rc={r.returncode}) on stats_logging.sma:\n{combined[-4000:]}"
            )
        if "Error" in combined or "error:" in combined.lower():
            raise BuildError(f"amxxpc reported errors:\n{combined[-4000:]}")

        self.plugin_amxx = out
        self.provenance.setdefault("build", {})["amxxpc_output"] = combined[-4000:]
        self.provenance["build"]["warnings"] = combined.count("Warning")
        self.provenance["build"]["defines"] = list(defines)
        return out

    def use_prebuilt_plugin(self, path: Path) -> Path:
        """Adopt an externally-built `.amxx` (the Docker build, or a CI
        artifact from the GHCR base-image compile path).

        Records its md5 like any other artifact — the deployment plan insists
        deployments are verified by md5 rather than by console banner, and the
        same logic applies to knowing what a test run actually exercised.
        """
        path = Path(path)
        if not path.is_file():
            raise BuildError(f"prebuilt plugin not found: {path}")
        dest = self.build_dir / "stats_logging.amxx"
        shutil.copy2(path, dest)
        self.plugin_amxx = dest
        self.provenance.setdefault("build", {})["prebuilt_from"] = str(path)
        return dest

    # -- staging -----------------------------------------------------------

    def stage_plugin(self, tree, *, plugins_rel="dod/addons/ktpamx/plugins") -> Path:
        """Drop the compiled plugin into an EphemeralTree."""
        if self.plugin_amxx is None:
            raise BuildError("no compiled plugin; call compile_plugin() or use_prebuilt_plugin()")
        return tree.overlay_file(self.plugin_amxx, f"{plugins_rel}/stats_logging.amxx")

    # -- manifest ----------------------------------------------------------

    def manifest(self) -> dict:
        """Provenance + md5 of everything, so a Lane B result is traceable to
        exact commits and exact bytes."""
        files = {}
        for label, p in (
            ("stats_logging.amxx", self.plugin_amxx),
            ("hlstats.pl", self.hlstats_pl),
        ):
            if p is not None and p.is_file():
                files[label] = {"path": str(p), "md5": _md5(p), "bytes": p.stat().st_size}
        for p in self.schema_sql + self.seed_sql:
            files[p.name] = {"path": str(p), "md5": _md5(p), "bytes": p.stat().st_size}
        return {"provenance": self.provenance, "files": files}

    def write_manifest(self, path: Path | None = None) -> Path:
        path = Path(path) if path else (self.build_dir / "artifact-manifest.json")
        path.write_text(json.dumps(self.manifest(), indent=2), encoding="utf-8")
        return path


def _provenance_cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Record an immutable four-repository Lane B bundle"
    )
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--markdown", type=Path, default=None)
    ap.add_argument(
        "--repository",
        action="append",
        nargs=4,
        metavar=("NAME", "REPOSITORY", "REQUESTED_REF", "RESOLVED_SHA"),
        required=True,
    )
    ap.add_argument("--workflow-ref", default="")
    ap.add_argument("--event-sha", default="")
    ap.add_argument("--run-url", default="")
    args = ap.parse_args(argv)

    repositories = {
        name: {
            "repository": repository,
            "requested_ref": requested_ref,
            "sha": resolved_sha,
        }
        for name, repository, requested_ref, resolved_sha in args.repository
    }
    try:
        bundle = record_bundle_provenance(
            args.manifest,
            repositories,
            workflow_context={
                "workflow_ref": args.workflow_ref,
                "event_sha": args.event_sha,
                "run_url": args.run_url,
            },
        )
    except BuildError as exc:
        ap.error(str(exc))

    markdown = render_bundle_provenance_markdown(bundle)
    if args.markdown is not None:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown, encoding="utf-8")
    print(markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(_provenance_cli())
