import inspect
import re
from pathlib import Path

import pytest

from tests.e2e_stats.artifacts import DEFAULT_SCHEMA_FILES, plan_schema_files
from tests.e2e_stats.metamod import FLEET_GAMEDLL_CRC32
from tests.source_anchors import PYTHON, assert_in_order, code_text, pawn_source
from scripts.lane_b_e2e import (gamerules_clock_preflight,
                                 match_epoch_interval,
                                 persist_preflight_failure,
                                replay_boot_flag_positions, run_exit_code,
                                run_match, wait_for_match_start_log,
                                stage_objective_wire_witness, stage_tree)


ROOT = Path(__file__).resolve().parents[2]


def test_objective_wire_witness_stages_exact_lifecycles_and_health():
    class FakeDb:
        def __init__(self):
            self.statements = []

        def scalar(self, query):
            assert "hlstats_Servers" in query
            return 1

        def sql(self, query):
            self.statements.append(query)

    class FakeDaemon:
        def __init__(self):
            self.lines = []

        def feed_line(self, line):
            self.lines.append(line)

    db, daemon = FakeDb(), FakeDaemon()
    evidence = stage_objective_wire_witness(db, daemon, map_name="dod_anzio")

    assert evidence["scenarios"] == [
        "start_complete", "start_stop_capture_stopped",
        "start_stop_context_reset", "left_censored_complete",
    ]
    assert evidence["evidence_scope"] == (
        "synthetic_wire_to_real_daemon_to_ephemeral_mysql"
    )
    assert evidence["production_polling_scope"] == (
        "separate_live_bot_capture_health_only"
    )
    assert len(db.statements) == 1
    assert "objective-witness-TEST" in db.statements[0]
    assert len(daemon.lines) == 19
    assert sum("KTP_CAPTURE_MANIFEST " in line for line in daemon.lines) == 1
    manifest = next(line for line in daemon.lines if "KTP_CAPTURE_MANIFEST " in line)
    assert '(schema "23")' in manifest
    assert '(map_revision_algorithm "sha256")' in manifest
    assert '(map_revision "' + ("0" * 64) + '")' in manifest
    objectives = [line for line in daemon.lines if "KTP_OBJECTIVE_ATTEMPT " in line]
    assert len(objectives) == 7
    assert sum('(kind "start")' in line for line in objectives) == 3
    assert sum('(kind "complete")' in line for line in objectives) == 2
    assert sum('(kind "stop")' in line for line in objectives) == 2
    assert sum('(stop_reason "capture_stopped")' in line for line in objectives) == 1
    assert sum('(stop_reason "context_reset")' in line for line in objectives) == 1
    assert any(
        '(kind "complete")' in line and '(attempt_id "1")' in line
        and '(sequence "8")' in line for line in objectives
    )
    health = [line for line in daemon.lines if "KTP_CAPTURE_HEALTH " in line]
    assert len(health) == 11
    assert any('(event_type "team_membership")' in line for line in health)
    objective_health = next(
        line for line in health if '(event_type "objective_attempt")' in line
    )
    assert '(attempted "7")' in objective_health
    assert '(enqueued "7")' in objective_health
    assert '(emitted "7")' in objective_health


def test_full_lane_builds_test_core_from_the_exact_amxx_checkout():
    workflow = (ROOT / ".github/workflows/lane-b-stats-e2e.yml").read_text()
    action = (ROOT / ".github/actions/build-ktpamx-laneb/action.yml").read_text()
    script = (ROOT / "scripts/build_ktpamx_laneb.sh").read_text()
    runner = (ROOT / "scripts/lane_b_e2e.py").read_text()

    assert "ref: feat/lane-b-fakeclient-players" not in workflow
    assert "repo: ${{ github.workspace }}/KTPAMXX" in workflow
    assert "          ref: HEAD" in workflow
    assert "CORE_AMXX_SHA" in workflow
    assert 'if [ "$CORE_AMXX_SHA" != "$BUNDLE_AMXX_SHA" ]' in workflow
    assert '-v "${PWD}/.github:/work/.github:ro"' in workflow
    assert '-v "${PWD}/sql:/work/sql:ro"' in workflow
    # `preprod` is retired on KTPAMXX, so neither side may carry it as a default:
    # the lane names its ref and the build refuses when nobody does.
    assert "    default: preprod" not in action
    assert "required: true" in action
    assert "inputs.ref == ''" in action
    assert 'REF="${LANEB_REF:-preprod}"' not in script
    assert 'REF="${LANEB_REF:-}"' in script
    assert "will not guess which core to build" in script
    assert "dodx-so-path:" in action
    assert "--dodx-so /work/build/dodx_ktp_i386.so" in workflow
    assert "--amxx-gamedata /work/build/artifacts/gamedata" in workflow
    assert '-v "${PWD}/config:/work/config:ro"' in workflow
    assert 'tree.overlay_file(dodx_so, "dod/addons/ktpamx/modules/dodx_ktp_i386.so")' in runner


def test_manual_lane_accepts_and_records_all_four_bundle_refs():
    workflow = (ROOT / ".github/workflows/lane-b-stats-e2e.yml").read_text()
    runner = (ROOT / "scripts/lane_b_e2e.py").read_text()

    assert "infrastructure_ref:" in workflow
    assert "matchhandler_ref:" in workflow
    assert "ref: ${{ env.INFRASTRUCTURE_REF }}" in workflow
    assert "ref: ${{ env.MATCHHANDLER_REF }}" in workflow
    assert "--amxx-ref   '${AMXX_SHA}'" in workflow
    assert "--daemon-ref '${DAEMON_SHA}'" in workflow
    assert "Record immutable four-repository bundle provenance" in workflow
    for name in ("infrastructure", "matchhandler", "amxx", "hlstatsx"):
        assert f"--repository {name} " in workflow
    assert "--artifact-manifest /work/build/artifacts/artifact-manifest.json" in workflow
    assert 'ap.add_argument("--artifact-manifest"' in runner
    assert "--require-complete-coverage" in workflow
    assert 'ap.add_argument("--require-complete-coverage"' in runner
    # Asked of the behaviour, not of the line: the old text assertion went
    # stale the moment the gating set stopped being every gap.
    assert run_exit_code(failures=[], gating_gaps=["cap_break: bot luck"],
                         require_complete_coverage=True) == 1
    assert run_exit_code(failures=[], gating_gaps=["cap_break: bot luck"],
                         require_complete_coverage=False) == 0


def test_both_lanes_apply_the_context_migrations_the_daemon_ref_carries():
    """The applied set is DERIVED from the ref under test, never spelled here.

    This counted each migration path twice in the workflow text. Once the list
    moved into DEFAULT_SCHEMA_FILES and both --schema blocks began expanding the
    builder's schema-migrations.txt, the count went to zero and the assertion
    sat red on main itself -- worse than no test, because a permanently-red
    check teaches everyone to skim past the whole lane's failures.

    Workflow shape is guarded in depth by tests/unit/test_lane_b_schema_list_drift.py,
    which config-tests.yml runs on every PR rather than only inside a Lane B job.
    """
    workflow = (ROOT / ".github/workflows/lane-b-stats-e2e.yml").read_text(
        encoding="utf-8")
    blocks = [chunk.split("--seed")[0] for chunk in workflow.split("--schema")[1:]]
    assert len(blocks) == 2, "expected one --schema block per lane (full, corpus)"
    for block in blocks:
        assert '"${schema_migrations[@]}"' in block
        assert not re.search(r"/work/build/artifacts/sql/migrate_\d+", block)

    context = (
        "sql/migrate_016_life_events.sql",
        "sql/migrate_017_capture_clocks_and_assists.sql",
        "sql/migrate_018_break_context_correlation.sql",
        "sql/migrate_019_clear_uncertified_frag_context.sql",
        "sql/migrate_020_frag_context_certified.sql",
        "sql/migrate_021_capture_observability.sql",
        "sql/migrate_022_objective_attempts_grenade_entities.sql",
        "sql/migrate_024_team_membership_intervals.sql",
        "sql/migrate_025_position_state_map_revision.sql",
    )
    assert set(context) <= set(DEFAULT_SCHEMA_FILES)
    migrations = [rel for rel in DEFAULT_SCHEMA_FILES if "migrate_" in rel]

    applied, skipped = plan_schema_files(
        DEFAULT_SCHEMA_FILES, frozenset(migrations), registered=DEFAULT_SCHEMA_FILES)
    assert skipped == []
    assert applied == list(DEFAULT_SCHEMA_FILES)

    # A daemon ref cut before the newest migrations still applies every context
    # one, in registered order, and skips only what the ref does not carry.
    cutoff = migrations.index("sql/migrate_025_position_state_map_revision.sql")
    applied, skipped = plan_schema_files(
        DEFAULT_SCHEMA_FILES, frozenset(migrations[:cutoff + 1]),
        registered=DEFAULT_SCHEMA_FILES)
    assert set(context) <= set(applied)
    assert skipped == migrations[cutoff + 1:]
    assert set(applied).isdisjoint(skipped)
    assert [rel for rel in applied if "migrate_" in rel] == migrations[:cutoff + 1]


def test_full_lane_carries_target_producer_clock_release_gates():
    runner = (ROOT / "scripts/lane_b_e2e.py").read_text()
    workflow = (ROOT / ".github/workflows/lane-b-stats-e2e.yml").read_text()

    assert "/work/config/analytics/accumulation_v6_schema22_2s.toml" in workflow
    assert "--report-profile /work/config/analytics/accumulation_v5_momentum.toml" not in workflow

    for emitted_key in (
        '"frag_context_match"', '"damage_match"', '"life_boundary_match"'
    ):
        assert emitted_key in runner
    for check in (
        "assertions.check_frag_producer_clocks(",
        "assertions.check_damage_producer_clocks(",
        "assertions.check_life_event_context(",
    ):
        assert check in runner
    assert "log_invariants.count_in_match" in runner
    assert run_exit_code(failures=[], gating_gaps=["frag_producer_clocks: none"],
                         require_complete_coverage=True) == 1


def test_full_lane_strictly_accounts_for_breakdrive_frag_diagnostics():
    runner = (ROOT / "scripts/lane_b_e2e.py").read_text()
    invariants = (ROOT / "tests/e2e_stats/log_invariants.py").read_text()

    assert "frag_context_diagnostic_evidence(" in runner
    assert '"frag_context_diagnostics"' in runner
    assert "assertions.check_frag_context_diagnostics(" in runner
    assert runner.count("expected_unmatched=expected_frag_diagnostics") == 2
    assert "[KTPBreakDrive.amxx] [BD] kill flag=" in invariants
    assert "lines[start:stop]" in invariants
    assert "expected_identities" in runner
    assert "observed_identities" in runner


def test_match_epoch_interval_is_exactly_match_and_half_scoped():
    class FakeDb:
        def __init__(self):
            self.query = ""

        def sql(self, query):
            self.query = query
            return ("start_epoch\tend_epoch\tproducer_activation_epoch\t"
                    "activation_receipt_epoch\n105\t120\t104\t107\n")

    db = FakeDb()
    interval = match_epoch_interval(
        db, match_id="diagnostic-TEST", half=1
    )

    assert interval == {
        "start_epoch": 105, "end_epoch": 120,
        "producer_activation_epoch": 104,
        "activation_receipt_epoch": 107,
    }
    assert "BINARY 'diagnostic-TEST'" in db.query
    assert "half=1" in db.query
    assert "ktp_capture_manifests" in db.query
    assert "cm.event_epoch AS producer_activation_epoch" in db.query
    assert "UNIX_TIMESTAMP(cm.created_at) AS activation_receipt_epoch" in db.query


def test_full_lane_scopes_statsme_and_frag_markers_per_match():
    runner = (ROOT / "scripts/lane_b_e2e.py").read_text()

    assert "log_invariants.producer_marker_scopes(" in runner
    assert "log_invariants.objective_attempt_marker_scopes(" in runner
    assert "ignored_producer_markers=buffered_frag_markers" in runner
    assert '"objective_attempt_marker_scope"' in runner
    assert "log_invariants.count_in_match(" in runner
    assert "source_rows_by_context=statsme_source_rows" in runner
    assert "diagnostic_match_log" in runner
    assert "assertions.check_statsme_unattributed_replay(" in runner
    assert "log_invariants.count_after_match(" in runner


def test_build_refuses_partial_lane_b_core_support():
    script = (ROOT / "scripts/build_ktpamx_laneb.sh").read_text()

    assert "amxmodx/meta_api.cpp" in script
    assert "modules/dod/dodx/moduleconfig.cpp" in script
    assert "build produced no dodx_ktp_i386.so" in script
    assert "the lane would either run blind or emit no bot weaponstats" in script


def test_daemon_starts_only_after_hlds_is_rcon_ready():
    text = (ROOT / "scripts/lane_b_e2e.py").read_text()
    runner = code_text(text, flavour=PYTHON, origin="lane_b_e2e.py")

    ready = 'print(f"server up (attempt {attempt})", flush=True)'
    daemon_start = "daemon.start()"
    assert len(runner.occurrences(daemon_start)) == 1
    assert_in_order(runner, ready, daemon_start)
    # Raw text on purpose: this one IS the rationale comment, and keeping the
    # reason beside the ordering is what is being pinned.
    assert "failed-attempt rows can neither be ingested" in text


def test_only_static_flag_positions_are_replayed_from_boot(tmp_path):
    log = tmp_path / "server.log"
    log.write_text(
        'L 01/01/2026 - 00:00:00: boot noise\n'
        'L 01/01/2026 - 00:00:01: KTP_FLAG_POSITION (flag_index "0")\n'
        'L 01/01/2026 - 00:00:02: "Bot<1><BOT><Allies>" killed "Other<2><BOT><Axis>"\n'
        'L 01/01/2026 - 00:00:03: KTP_FLAG_POSITION (flag_index "1")\n'
    )

    class FakeDaemon:
        def __init__(self):
            self.lines = []

        def feed_line(self, line):
            self.lines.append(line)

    daemon = FakeDaemon()
    assert replay_boot_flag_positions(daemon, log) == 2
    assert len(daemon.lines) == 2
    assert all("KTP_FLAG_POSITION " in line for line in daemon.lines)


def test_stage_tree_overlays_lane_b_dodx(tmp_path):
    hlds = tmp_path / "hlds"
    hlds.mkdir()
    (hlds / "hlds_linux").write_text("runner")

    config = tmp_path / "config"
    config.mkdir()
    (config / "plugins.ini").write_text("stats_logging.amxx\n")
    dod_configs = config / "dod-configs"
    dod_configs.mkdir()
    (dod_configs / "ktpbasic.cfg").write_text(
        "mp_clan_match 1\nmp_timelimit 20\n")
    (dod_configs / "ktp_anzio.cfg").write_text(
        "exec configs/ktpbasic.cfg\n")

    core = tmp_path / "ktpamx_i386.so"
    dodx = tmp_path / "dodx_ktp_i386.so"
    plugin = tmp_path / "stats_logging.amxx"
    server_cfg = tmp_path / "server.cfg"
    core.write_bytes(b"lane-b core")
    dodx.write_bytes(b"lane-b dodx")
    plugin.write_bytes(b"plugin")
    server_cfg.write_text("sv_lan 1\n")
    gamedata = tmp_path / "gamedata"
    for rel in (
        "common.games/master.games.txt",
        "common.games/functions.engine.txt",
        "common.games/globalvars.engine.txt",
        "common.games/gamerules.games/master.games.txt",
        "common.games/gamerules.games/dod/offsets-cdodteamplay.txt",
    ):
        path = gamedata / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((rel + "\n").encode())
    stale = hlds / "dod/addons/ktpamx/data/gamedata/stale.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("baked stale data")

    tree, _, provenance = stage_tree(
        hlds,
        ktpamx_so=core,
        dodx_so=dodx,
        amxx_gamedata=gamedata,
        plugin=plugin,
        config_dir=config,
        server_cfg_fixture=server_cfg,
    )

    staged = tree.path / "dod/addons/ktpamx/modules/dodx_ktp_i386.so"
    assert staged.read_bytes() == b"lane-b dodx"
    assert (tree.path / "dod/configs/ktpbasic.cfg").read_text() == (
        "mp_clan_match 1\nmp_timelimit 20\n")
    assert (tree.path / "dod/configs/ktp_anzio.cfg").read_text() == (
        "exec configs/ktpbasic.cfg\n")
    staged_gamedata = tree.path / "dod/addons/ktpamx/data/gamedata"
    assert not (staged_gamedata / "stale.txt").exists()
    assert (staged_gamedata / "common.games/globalvars.engine.txt").read_bytes() == (
        gamedata / "common.games/globalvars.engine.txt").read_bytes()
    assert provenance["tree_sha256"] == provenance["staged_tree_sha256"]
    assert provenance["file_count"] == 5


class _PreflightHandle:
    def __init__(self, output):
        self.output = output
        self.commands = []

    def rcon(self, command):
        self.commands.append(command)
        return self.output


def _preflight(tmp_path, output, *, log_extra="",
               crc_path="/opt/hlds/dod/dlls/dod_i386.so", crc=FLEET_GAMEDLL_CRC32):
    log = tmp_path / "server.log"
    crc = (f"GameConfig CRC computed server={crc} ({crc_path})\n"
           if crc_path is not None else "")
    log.write_text(crc + log_extra)
    handle = _PreflightHandle(output)
    result = gamerules_clock_preflight(handle, log)
    assert handle.commands == ["ktp_bd_clock_preflight"]
    return result


def test_clock_preflight_accepts_exact_server_crc_and_live_clock(tmp_path):
    result = _preflight(
        tmp_path,
        "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=1195.25 limit=1200.00",
    )
    assert result["status"] == "ok"
    assert result["server_crc"][0]["path"].endswith("/dod/dlls/dod_i386.so")


@pytest.mark.parametrize("output", [
    "KTP_BD_CLOCK_PREFLIGHT gamerules=0 round=-1.00 limit=1200.00",
    "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=-1.00 limit=1200.00",
    "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=nan limit=1200.00",
    "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=10.00 limit=0.00",
    "unrelated output",
    ("KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=10.00 limit=1200.00 "
     "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=10.00 limit=1200.00"),
])
def test_clock_preflight_fails_closed_on_bad_or_ambiguous_marker(tmp_path, output):
    assert _preflight(tmp_path, output)["status"] == "pipeline"


def test_clock_preflight_rejects_warning_missing_crc_and_wrong_library(tmp_path):
    marker = "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=10.00 limit=1200.00"
    for message in (
        'Unable to prove declared mm_gamedll "dlls/dod_i386.so"',
        'Unable to load library "server"',
        'GameConfig CRC mismatch for library "server"',
    ):
        warning = _preflight(tmp_path, marker, log_extra=message + "\n")
        assert warning["status"] == "pipeline"
        assert warning["resolver_warnings"]
    assert _preflight(tmp_path, marker, crc_path=None)["status"] == "pipeline"
    assert _preflight(
        tmp_path, marker, crc_path="/opt/hlds/metamod/metamod.so"
    )["status"] == "pipeline"


def test_clock_preflight_rejects_the_stock_game_dll(tmp_path):
    marker = "KTP_BD_CLOCK_PREFLIGHT gamerules=1 round=10.00 limit=1200.00"
    stock = _preflight(tmp_path, marker, crc_path="/opt/hlds/dod/dlls/dod.so")
    assert stock["status"] == "pipeline"
    assert "dod/dlls/dod_i386.so" in stock["detail"]
    other = _preflight(tmp_path, marker, crc="1BEDADC8")
    assert other["status"] == "pipeline"
    assert "1BEDADC8" in other["detail"] and FLEET_GAMEDLL_CRC32 in other["detail"]


def test_wait_for_match_start_log_matches_only_this_match(tmp_path):
    log = tmp_path / "server.log"
    log.write_text(
        'L 09/29/2026 - 16:58:01: KTP_MATCH_START (matchid "other-TEST") '
        '(map "dod_anzio")\n')
    assert not wait_for_match_start_log(log, "mine-TEST", timeout=0.2, poll=0.05)
    with log.open("a") as fh:
        fh.write('L 09/29/2026 - 16:58:09: KTP_MATCH_START (matchid "mine-TEST") '
                 '(map "dod_anzio")\n')
    assert wait_for_match_start_log(log, "mine-TEST", timeout=0.2, poll=0.05)


def _run_match_code():
    """`run_match` with its comments and docstring excluded.

    Nearly half of what `inspect.getsource` returns here is prose, and prose
    about a step is written above it -- so on raw text a note naming a hook
    moves that anchor earlier and these orderings hold whatever the code does.
    """
    return code_text(inspect.getsource(run_match), PYTHON, "run_match")


def test_run_match_waits_on_go_live_before_the_after_live_hook():
    assert_in_order(_run_match_code(), "wait_for_match_start_log(", "after_live()")


def test_clock_preflight_runs_after_config_settle_and_before_play_hooks():
    assert_in_order(_run_match_code(), "time.sleep(5.0)", "after_live()",
                    "before_play()")


def test_clock_preflight_parser_is_bound_to_pawn_producer_and_no_boot_retry():
    pawn = pawn_source(ROOT / "tests/e2e_stats/diagnostics/KTPBreakDrive.sma")
    runner = (ROOT / "scripts/lane_b_e2e.py").read_text()
    assert 'register_srvcmd("ktp_bd_clock_preflight"' in pawn
    assert "dodx_has_gamerules()" in pawn
    assert "dodx_get_round_time()" in pawn
    assert 'server_print("KTP_BD_CLOCK_PREFLIGHT gamerules=%d round=%.2f limit=%.2f"' in pawn
    assert 'handle.rcon("ktp_bd_clock_preflight")' in runner
    assert "if server_started:\n                    run_error = e\n                    break" in runner


def test_strict_preflight_failure_is_persisted_before_exception_exit(tmp_path):
    report = {
        "map": "dod_anzio",
        "gamerules_clock_preflight": {
            "status": "pipeline", "detail": "gamerules unavailable",
            "server_crc": [],
        },
    }
    failures = []
    out = tmp_path / "lane-b.json"
    summary = tmp_path / "lane-b.md"
    persist_preflight_failure(
        report, failures, "strict preflight failed",
        out_path=out, summary_path=summary,
    )
    assert '"gamerules_clock_preflight"' in out.read_text()
    assert '"strict preflight failed"' in out.read_text()
    assert "GameRules / round-clock preflight" in summary.read_text()
    assert "FAIL" in summary.read_text()


def test_harness_unit_tests_skip_callers_and_this_repos_trigger_covers_their_inputs():
    from fnmatch import fnmatch

    workflow = (ROOT / ".github/workflows/lane-b-stats-e2e.yml").read_text()
    caller = (ROOT / ".github/workflows/lane-b-corpus-main.yml").read_text()
    step = workflow.split("      - name: Lane B harness unit tests\n", 1)[1]
    step = step.split("\n      - name: ", 1)[0]
    assert ("if: ${{ github.repository == format('{0}/KTPInfrastructure', "
            "github.repository_owner) }}") in step

    trigger = caller.split("  pull_request:\n", 1)[1].split("  workflow_dispatch:", 1)[0]
    globs = re.findall(r"^\s+- '([^']+)'$", trigger, re.M)

    def covered(path):
        return any(fnmatch(path, g) for g in globs)

    # Skipping in callers is only honest while this repo's own PRs still run it.
    assert not covered("docs/probe.md")
    mounts = re.findall(r'-v "\$\{PWD\}/([^:]+):/work/', step)
    assert {"scripts", "sql", "config"} <= set(mounts)
    for mount in ("scripts", "sql", "config"):
        assert covered(f"{mount}/probe/x.py"), mount
    named = re.findall(r"^\s+(tests/\S+)\s*\\?$", step, re.M)
    assert "tests/e2e_stats" in named
    for path in named:
        probe = path if path.endswith(".py") else f"{path}/probe.py"
        assert covered(probe), path
    for helper in ("tests/unit/conftest.py", "tests/source_anchors.py",
                   "tests/integration/match_flow.py"):
        assert covered(helper), helper
