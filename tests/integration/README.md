# KTP Tier 2 Match-Flow Integration Tests

Pytest suite that boots `hlds_linux` with a test-mode KTPMatchHandler.amxx
+ KTPWitness.amxx and exercises the match-flow state machine via the
`amx_ktp_test_*` RCON commands shipped in KTPMatchHandler 0.10.122
(current fleet build 0.10.146 — the spine test pins the exact expected
version; the layout sketch below predates several later test files).

Asserts on three observable surfaces:

1. **`amx_ktp_test_get_state` JSON** — in-memory state of the state machine
   (matchType, currentHalf, matchLive, matchId, scores, captains).
2. **`log_ktp` event lines** in `addons/ktpamx/logs/L<MMDD>.log` — write-
   through audit trail of state transitions.
3. **`addons/ktpamx/logs/witness.jsonl`** — KTPWitness.amxx records every
   `ktp_match_start` / `ktp_match_end` forward dispatch as proof that the
   forward reached at least one downstream consumer (same dispatch path
   KTPHLTVRecorder uses in production).

## Layout

```
tests/integration/
├── __init__.py
├── conftest.py              # session-scoped hlds fixture + autouse reset
├── match_flow.py            # MatchDriver class wrapping amx_ktp_test_* rcons
├── log_tail.py              # log_ktp + witness.jsonl polling helpers
├── fake_relay.py            # stdlib HTTP mock of the Discord relay (Session 3 prep)
├── test_match_flow_spine.py # tests 1 / 3 / 4 / 6 (Session 2 — the spine)
├── test_fake_relay.py       # mock-side smoke of fake_relay (Session 3 prep)
├── witness/                 # KTPWitness.amxx source + compile.sh
└── README.md
```

## Prerequisites

### Build artifacts

1. **Test-mode KTPMatchHandler.amxx** — this is the
   `compiled/test/KTPMatchHandler.amxx` artifact, NOT the production
   `compiled/KTPMatchHandler.amxx`:

   ```bash
   cd KTPMatchHandler
   KTP_TEST_MODE=1 bash compile.sh
   ```

2. **KTPWitness.amxx**:

   ```bash
   cd KTPInfrastructure/tests/integration/witness
   bash compile.sh
   ```

### Server tree

The hlds server needs a `serverfiles/` tree with:

- `hlds_linux` + the dod/ tree (extract from KTP DoD Server staging,
  or use the same `extract-artifacts` make target Tier 1 smoke uses)
- KTPAMXX dlls + modules already in place (per the standard `clone-ktp-stack`
  layout)
- `dod/addons/ktpamx/plugins/` containing:
  - `KTPMatchHandler.amxx` — the test-mode build (replace the production one)
  - `KTPWitness.amxx`
  - `KTPHudObserver.amxx` — required for `test_hud_observer_contract.py`
    (build with the standard amxxpc Docker invocation in
    `DoD-hud-observer/CLAUDE.md` § "Compiling the AMXX Plugin")
- `dod/addons/ktpamx/configs/plugins.ini` listing them:

  ```
  admin.amxx
  KTPMatchHandler.amxx debug
  KTPWitness.amxx debug
  KTPHudObserver.amxx debug   ; required for test_hud_observer_contract.py
  ```

  (Strip everything else for the tightest signal — production plugins
  pull in services that fail-loud when their server endpoints aren't
  reachable from the test host.)

  KTPHudObserver's `dod_hud_url` and `dod_hud_key` cvars are overridden
  per-session by the `_hud_cvars_setup` fixture (writes to `dod/server.cfg`).
  The plugin POSTs every event to a `FakeIngest` loopback listener; the
  contract tests assert the JSON envelope shape downstream consumers expect.

### Filesystem

**WSL caveat (memory `wsl_drvfs_hlds_incompatibility.md`)**: hlds_linux
core-dumps when booted from a `/mnt/...` DrvFs mount. Subprocess-boot
mode requires the serverfiles tree on a real ext4 mount.

For Windows dev: `cp -r '/mnt/n/Nein_/KTP Git Projects/KTP DoD Server/serverfiles/.' ~/ktphlds-test/`
once, then drop the test-mode binaries into `~/ktphlds-test/dod/addons/...`
and point `KTP_HLDS_SERVERFILES` at it.

For the data server (real Linux ext4): the existing `/home/dodserver/dod-27015/serverfiles/`
works directly. Or stage a separate copy under `/tmp/integration-test/`
to avoid touching production trees.

### Steam runtime requirement (verified 2026-05-04 attempt)

**hlds_linux refuses to boot without a working Steam authentication
runtime**, even with `+sv_lan 1` (the boot-subprocess driver passes
this; doesn't help). The engine logs:

```
[S_API FAIL] SteamAPI_Init() failed; SteamAPI_IsSteamRunning() failed.
dlopen failed trying to load: steamclient.so
[S_API FAIL] SteamAPI_Init() failed; unable to locate a running instance
of Steam, or a local steamclient.dll.
FATAL ERROR (shutting down): Unable to initialize Steam.
```

What's needed:
1. **`steamclient.so` reachable** — engine looks at `~/.steam/sdk32/steamclient.so`
   AND in the serverfiles cwd as bare `steamclient.so`. Both must resolve.
   On production game servers this is set up by `steamcmd` install.
2. **A live Steam authentication context** — even the dlopen-success path
   gates on `SteamAPI_IsSteamRunning()`, which checks for an actual
   running steam daemon / shared-mem segment.

A 2026-05-04 attempt confirmed the rest of the test path works:
- `KTPMatchHandler.amxx` (test-mode) loaded cleanly
- `KTPWitness.amxx` loaded cleanly
- KTPAMXX extension mode initialized; ReAPI / DODX / amxxcurl modules
  attached
- Plugins.ini surgery worked
- 3 plugins precached, plugin_init deferred to server-activate

… but Steam init blocks final boot. Workaround paths:

- **Install `steamcmd` in WSL** (~100MB; needs network access; one-time
  setup): `sudo apt install steamcmd` then run `steamcmd +login anonymous +quit`
  to populate `~/.steam/sdk32/steamclient.so` symlinks correctly.
- **Run on the data server** (`/tmp/integration-test/` tree per above)
  where steamcmd is already installed.
- **External-server mode** (`KTP_HLDS_HOST` set) against an instance
  with test-mode plugins staged. Caution: don't confound an instance
  that's currently part of a canary experiment (e.g., ATL:27019 is
  perpetually in something).
- **Session 5's CI-runner registration** — long-term resolution.

## Running

Three modes (priority order — first one configured wins):

### Mode 1: External server (fastest iteration)

Operator boots hlds once, leaves it running. Tests connect to its rcon.
Each test calls `amx_ktp_test_reset` between runs for clean state.

```bash
export KTP_HLDS_HOST=127.0.0.1
export KTP_HLDS_PORT=27999
export KTP_HLDS_RCON_PASSWORD=integration
export KTP_HLDS_SERVERFILES=$HOME/ktphlds-test  # for log/witness reads

cd KTPInfrastructure
pytest tests/integration -v
```

### Mode 2: Subprocess boot (CI / one-shot)

Each test session boots hlds fresh. ~10s startup cost amortized over
the session (session-scoped fixture).

```bash
export KTP_HLDS_SERVERFILES=$HOME/ktphlds-test

cd KTPInfrastructure
pytest tests/integration -v
```

### Mode 3: Skip (no env)

If neither `KTP_HLDS_HOST` nor `KTP_HLDS_SERVERFILES` is set, all tests
skip cleanly with a message pointing at this README. Useful for `pytest`
runs on a dev box without the hlds environment.

## Skips must be in the skip baseline

On the CI runner a skipped test looks exactly like a passing one, in the job
result, the last-run marker and the heartbeat. So the Tier 2 job **fails on any
skip that `skip_baseline.json` does not name**, checked by
`scripts/tier2_skip_baseline.py` against the session report the conftest writes.

- **Adding a test that can skip on the runner** (for example a case that skips
  with `OWED: stage the ... build` until a test artifact is staged): add its
  node id and a reason to `skip_baseline.json` **in the same PR**. Without it
  that PR's own Tier 2 run goes red.
- The node id is exactly what `pytest -v` prints, parameters included:
  `tests/integration/test_x.py::test_name[param]`. The reason says why it may
  skip and what ends it; an entry without one is refused.
- **When a baselined test starts passing**, the job prints a
  `Baselined skip now PASSES` notice and stays green. Remove the entry then
  (for an `OWED` case, in the PR or follow-up that stages the build).
- A skip that only fires off the runner (Mode 3, a missing optional tool)
  does not need an entry; the check runs only in CI.

## Test surface (Session 2 — spine)

| # | Name | Asserts |
|---|------|---------|
| 1 | `test_1_plugin_load_and_version_pin` | `amx_ktp_versions` lists KTPMatchHandler at the version pinned in `EXPECTED_KTPMATCHHANDLER_VERSION` (currently 0.10.147). Catches the "source bumped, deployed binary stale" class. |
| 3 | `test_3_setup_match_enters_prestart` | `amx_ktp_test_setup_match 0` returns a `<systime>-TEST` match_id; state shows COMPETITIVE matchType + non-live + non-pending; synthetic captains in place; TEST_SETUP log line written. |
| 4 | `test_4_advance_pending_enters_pending` | `amx_ktp_test_advance_pending` flips `matchPending` 0 → 1; PENDING_BEGIN log line emitted (production-shape event downstream consumers gate on). |
| 6 | `test_6_advance_live_fires_match_start_forward` | `amx_ktp_test_advance_live 1` flips `matchLive` 0 → 1, sets `currentHalf=1`, fires `ktp_match_start` forward (witness.jsonl row with matching matchId/matchType/half). **The load-bearing test of the spine** — proves cross-plugin forward dispatch works end-to-end. |

## Test surface — KTPHudObserver contract (DRAFT)

`test_hud_observer_contract.py` adds a SECOND downstream consumer alongside
KTPWitness — instead of just proving "the forward dispatched", it proves
"HUD Observer's hook ran AND the JSON envelope it shipped matches the
contract `DoD-hud-observer/backend/src/handler/ingest.ts` reads from."

| Test | Asserts |
|------|---------|
| `test_hud_observer_loaded_and_version_pin` | `amx_ktp_versions` lists `KTP HUD Observer` at the version pinned in `EXPECTED_KTPHUDOBSERVER_VERSION`. Same shape as the spine `test_1`; catches stale-binary drift on the HUD Observer side. |
| `test_ktp_match_start_envelope_shape` | After `advance_live(1)`, fake_ingest captured a `ktp_match_start` POST with `match_id`/`map`/`match_type`/`half`/`tick`/`plugin_sent_at` envelope fields populated. **The contract-validation core** — catches silent data-loss regressions from forward-arg refactors. |
| `test_ktp_match_end_envelope_shape` | After `end_match(3, 1)`, fake_ingest captured a `ktp_match_end` POST with the same envelope + `allies_score=3`/`axis_score=1`. Asymmetric scores so a swap-bug surfaces. |

Follow-up PRs (out of first-cut scope): DODX-forward consumption, alt
match-type variants, half-2 transition + score carryover, flag events,
roster dump, auth-rejection path.

## Test surface — plugin state across map changes

`test_map_change_plugin_state.py` drives real map changes against the
KTPWitness 1.9.0 probe (see `witness/README.md`).

| Test | Asserts |
|------|---------|
| `test_console_changelevel_control_fires_next_map_init_task` | Ungated control: a console `changelevel` reaches the next map's `plugin_init` and its task fires. |
| `test_precache_state_survives_to_plugin_init_on_two_later_maps` | KTPAMXX#202: an Array, a task and an `RH_SV_Rcon` hook created in `plugin_precache` survive to `plugin_init` on map B and map C. |
| `test_map_change_inside_task_keeps_next_map_init_task[map\|changelevel]` | KTPAMXX#203: a map change run from inside a task callback does not wipe the task the next map's `plugin_init` arms. |

The last two SKIP until the runner core is build 6070 or later, and name the
core they found. `KTP_MAPCHANGE_PROBE_FORCE=1` runs them on any core; on an
older core they must fail.

## Test surface — match reservations config

`test_reservations_config.py` writes `reservations.ini` into the runner's own
`addons/ktpamx/configs/` (backing up any existing file and restoring it after),
changes level so KTPMatchHandler 0.10.200+ re-reads it, and loads feed bodies
through the test-mode `amx_ktp_test_resv_load`.

| Test | Asserts |
|------|---------|
| `test_no_file_means_the_feature_is_off` | No file: `RESV_CONFIG_LOAD status=skip`, and both `ktp_resv_status` and `ktp_handoff_status` report `configured=0`. |
| `test_fake_values_load_and_no_secret_reaches_the_log` | Fake URLs and secrets load (`url_set=yes secret_set=yes`, `configured=1` on both), and neither secret appears in the AMXX log or any rcon readback. |
| `test_a_placeholder_secret_is_dropped[...]` | A secret containing PLACEHOLDER (any case) is dropped, so the feature stays off; the URL still loads. |
| `test_an_active_block_is_held_in_audit_mode` | With `ktp_resv_mode 1`, a loaded block covering now reads back as trusted and active. |
| `test_a_truncated_feed_keeps_the_last_good_list` | A body without `end` is rejected and the previous blocks stay. |

`ktp_resv_mode` is held at 0 while a file is in place so the fake feed is
never polled. The pickup gate itself is covered by `test_reservations_gate.py`,
below.

## Test surface — match reservations pickup gate

`test_reservations_gate.py` loads a fake feed with `amx_ktp_test_resv_load`,
pins the gate's clock with `amx_ktp_test_resv_now`, and asks the real
`resv_gate` through the test-mode `amx_ktp_test_resv_gate <12man|scrim>` (the
same call the `.12man`/`.scrim` command and menu make first). It skips when the
pinned KTPMatchHandler has no such rcon, and when the runner has its own
`reservations.ini` configured (a live poll could replace the fake list).

| Test | Asserts |
|------|---------|
| `test_a_reserved_window_blocks_a_pickup` | `ktp_resv_mode 2`, block covering now: `.12man` and a scrim with no booked player are refused, each with `RESV_REFUSED` naming the type and block. |
| `test_an_expired_reservation_allows_a_pickup` | Same feed shape with the block over: refused one second before `end` (control), allowed at `end` and after it, and the block never reaches the log. |
| `test_audit_mode_logs_but_allows` | `ktp_resv_mode 1`, block covering now: `.12man` is allowed, `RESV_WOULD_REFUSE` is logged, one "would refuse" notice reaches the default Discord channel, and no `RESV_REFUSED` is written. |

Not covered: the go-live gate in `cmd_ready` (its refusal tears down a pending
match this harness does not build), and a scrim let in by a booked player
(needs a client with a real SteamID on Allies or Axis).

## Test surface — quit right after a map change

`test_shutdown_after_changelevel.py` boots its own `hlds_linux` (not the
session server), sends `changelevel` over rcon, then types `quit` on the
server's console as soon as the changelevel reply arrives, so the quit lands in
the first frames after the load. The engine refuses `quit` over rcon; the
console is also the path LinuxGSM uses on the fleet. That is the order that crashed a fleet instance at a nightly restart
(KTPAMXX#211: plugin tasks ran after `Host_ShutdownServer` freed entity data).

| Test | Asserts |
|------|---------|
| `test_quit_right_after_changelevel_exits_cleanly` | Over `KTP_QUIT_SMOKE_CYCLES` boots (default 3), the server exits on `quit` within the timeout, is not killed by a signal, and leaves no `/tmp/core.hlds_linux.<its pid>.*`. |

On a runner core older than build 6091 it is a non-strict xfail, because a
crash there is the bug #211 fixed. It cannot force a task into the exact
shutdown frame, so a green run lowers the odds of a regression rather than
proving there is none. If the runner service runs with `ulimit -c 0` no core is
written; the signal check still catches the crash.

## Test surface — KTPPracticeMode enter and exit

`test_practice_mode_enter_exit.py` drives the test-mode build's
`amx_ktp_prac_test_enter` and `amx_ktp_prac_test_exit [0|1|2]` (KTPPracticeMode
1.4.12+), which run the real `.practice` and exit paths.

| Test | Asserts |
|------|---------|
| `test_enter_and_exit_restore_hostname_timelimit_and_cheats` | Entering sets the hostname to `<base> - PRACTICE`, `mp_timelimit` to 99 and `sv_cheats` to 1; exiting puts all three back to their starting values. |
| `test_exit_leaves_a_match_hostname_alone` | A ` - KTP - PENDING` hostname written during practice survives the exit (before 1.4.12 the exit wrote the cached base name over it). |

Both SKIP until that build is staged with `scripts/stage-runner.py`; once the
manifest records 1.4.12 or later, a build without the commands FAILS. The
version pin in `test_practice_mode_grenade_refill.py` accepts a `+test`/`-test`
marker on the reported version and still rejects a different base.
`tests/unit/test_tier2_practice_mode_cases.py` runs both cases offline against an
emulated server, including the 1.4.11 exit they must fail on.

`test_practice_mode_match_cancel.py` covers a match started from practice and
cancelled before it goes live, using the same build and the same skip and fail gate:

| Test | Asserts |
|------|---------|
| `test_match_cancelled_before_live_restores_the_timelimit` | With practice on, `amx_ktp_test_setup_match` puts KTPMatchHandler in pre-start. Practice's own 5 s poll hands off (`amx_ktp_prac_test_state` reads practice=0 awaiting_match_live=1) and leaves `mp_timelimit` at 99. After `amx_ktp_test_reset` clears the match with no `ktp_match_start`, the handoff watch puts `mp_timelimit` back to its starting value. |

## Test surface — KTPFileChecker sound entries

`test_file_checker_sound_entries.py` proves the server half of how sound entries in
`ktp_file.ini` are matched. It writes the runner's list twice, each time with one player
model as a control and the same five player sounds: first with a `sound/` prefix, then
bare. After each `changelevel` it reads FileChecker's `Coverage on <map>: N listed, M
enforced` line (2.11+).

| Test | Asserts |
|------|---------|
| `test_bare_sound_entries_are_enforced_and_prefixed_ones_are_not` | Prefixed: only the model is enforced (M = 1). Bare: at least one sound is enforced too (M >= 2). The runner's own list is restored byte for byte. |

It SKIPS while the runner's FileChecker is older than 2.11 (it mirrors the fleet's build),
and when the coverage line has no count (no `RH_SV_AddResource` in the runner's ReAPI).
The client half, where a modified sound produces one `inconsistent_file` and one audit
embed, needs a real client sending file hashes. Tier 2 has none, so that half is a
manual check on a test instance.

## Test surface — ReAPI hookchain lifetime

`test_reapi_hookchain_lifetime.py` drives the KTPWitness 1.10.0 hookchain probe
through real map changes.

| Test | Asserts |
|------|---------|
| `test_init_hook_fires_once_per_rcon_after_two_map_changes` | Ungated. On map B and map C one rcon reaches the `plugin_init` `RH_SV_Rcon` handler exactly once. |
| `test_precache_hook_fires_once_per_rcon_after_two_map_changes` | The same for the `plugin_precache` handler. Needs core build 6070+. |
| `test_changelevel_post_handler_does_not_fire` | A changelevel that goes through runs the `RH_Host_Changelevel_f` pre handler once and the post handler never. Needs ReAPI `.369`+. |
| `test_restart_after_set_mapname_reloads_the_real_map` | `rh_set_mapname` then `restart` reloads the real map and clears the override. Needs ReAPI `.369`+. |

The ReAPI version comes from `amx modules`. `KTP_REAPI_PROBE_FORCE=1` runs the
two ReAPI-gated cases on any module; on an older one they must fail.

## Test surface — KTPAdminAudit ban on reconnect

`test_admin_ban_reconnect.py` asserts that an id banned in-game is refused when
it joins again, still after a map change, and let in after `.unban`
(KTPAdminAudit 2.10.0+ enforces admin bans in the plugin). Tier 2 has no client
with a SteamID, so the case drives three test-mode hooks the plugin does not
have yet (`amx_ktp_audit_test_ban`, `_join`, `_unban`; contract in the file's
docstring). It SKIPS until a test-mode KTPAdminAudit build with them is loaded on
the runner. `tests/unit/test_tier2_admin_ban_reconnect.py` runs it offline
against an emulated plugin, including one whose join check ignores admin bans.

## Future sessions

- **Session 3 (~8h)** — Phase B/C/D fill-out: DODX context propagation,
  HLStatsX `KTP_MATCH_START` log line, Discord embed POST verification
  (the `fake_relay.py` mock + 11 mock-side smoke tests landed 2026-05-04
  as Session 3 prep), tech pause / resume, half/match-end. Remaining
  Session 3 work is wiring KTPMatchHandler at the mock URL via fixture-
  injected discord.ini override + writing the actual end-to-end Discord
  POST tests — the mock contract is now stable + reusable.
- **Session 4 (~8h)** — Phase E/F: alt match types (.scrim / .draft /
  .12man) + admin recovery (`ktp_forcereset`, `ktp_restarthalf`).
- **Session 5 (~6h)** — Phase G/H + flake hardening + CI wiring (self-
  hosted runner registration on data server + GitHub workflow + Allure
  publish).

See `KTPInfrastructure/TEST_INFRASTRUCTURE_PLAN.md` § Tier 2 for the full
roadmap.

## Cross-references

- `KTPMatchHandler/CHANGELOG.md` § 0.10.122 — test-mode build flag + RCON command set
- `KTPInfrastructure/tests/integration/witness/README.md` — why a separate
  witness plugin (vs scraping log_ktp lines)
- Memory `wsl_drvfs_hlds_incompatibility.md` — ext4 requirement
- Memory `extension_mode_no_fakemeta.md` — why we drive the state machine
  directly instead of synthesizing fake clients
- Memory `amxx_rcon_output_format.md` — `amx_ktp_versions` output shape
