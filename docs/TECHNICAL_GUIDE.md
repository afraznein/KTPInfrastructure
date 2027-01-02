# KTP Competitive Infrastructure - Technical Guide

*A comprehensive ecosystem of custom engine modifications, extension modules, match management plugins, and supporting services designed for competitive 6v6 Day of Defeat gameplay.*

**No Metamod Required** - Runs on Linux and Windows via ReHLDS Extension Mode

**Last Updated:** 2026-11-28. Every layer section, the supporting-services section, the fleet and release-engineering section and the command reference were re-read against `origin/main` of the owning repository on that date and corrected; a number of snippets that had been illustrative rather than real were replaced with the code as it is. The CPU placement notes, the netcode tuning list and the feature comparison matrix were checked separately on 2026-11-29, against `provision/`, `config/online/dodserver.cfg.example` and component source. Not re-verified: anything about hosts that only a live fleet read can confirm. The private components (anti-cheat, admin bot, profile aggregator, league website) are described by purpose only.

**Doc home note:** This file (and `DEVELOPMENT_HISTORY.md`) used to live in `KTPMatchHandler/` for historical reasons — they predated the existence of `KTPInfrastructure/`. Moved to their proper home 2026-04-25.

**What this document is:** the engineering reference for the whole stack. It aims to leave a contributor or future maintainer understanding *how* each layer works and *why* it's built this way — the extension-loader mechanism, the hookchain model, the extension-mode lifecycle and its bug class, the async I/O designs, the match-flow state machine, the stats capture contract, the deploy pipeline, and the fleet platform.

**What it deliberately does not carry: current version numbers.** The deploy pipeline moves weekly, and every version pin this document ever held went stale. What the fleet runs is recorded in the fleet version table kept with the operations notes, where a build is identified by the checksum of the binary, never by a banner or a label. Each repository's `CHANGELOG.md` has the release history, and [DEVELOPMENT_HISTORY.md](DEVELOPMENT_HISTORY.md) has the dated narrative.

- ⏳ Inline "(introduced in vX.Y)" markers in section prose are historical attribution, not current-version claims.
- ⏳ Possible split into per-layer docs (ENGINE.md / SCRIPTING.md / MODULES.md / PLUGINS.md / SERVICES.md / ADMIN.md). Multi-session restructure; deferred.

[Architecture](#six-layer-architecture) | [Components](#component-documentation) | [Installation](#complete-installation-guide) | [Repositories](#github-repositories)

---

## Six-Layer Architecture

The KTP stack eliminates Metamod dependency through a custom extension loading architecture. KTPAMXX loads directly as a ReHLDS extension, and modules like KTP-ReAPI interface through KTPAMXX's module API instead of Metamod hooks.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 6: Application Plugins (AMX Plugins)                                 │
│  KTPMatchHandler           - Match workflow, pause, OT, score persistence,  │
│                              Discord, HLStatsX                              │
│  KTPHLTVRecorder          - HLTV health checks + demo-rename markers        │
│                             (recording itself is always-on, HLTV-cfg-driven)│
│  KTPCvarChecker           - Real-time cvar enforcement + Discord grouping   │
│  KTPFileChecker           - File consistency validation (audit-only)        │
│  KTPAdminAudit            - Menu kick/ban/changemap + timed + central bans  │
│  KTPPracticeMode          - Practice mode with .grenade, noclip, HUD        │
│  KTPGrenadeLoadout         - Custom grenade loadouts per class via INI      │
│  KTPGrenadeDamage         - Grenade damage reduction by configurable %      │
│  KTPScoreTracker          - Verbose capture scoring + per-cap Discord events│
│  KTPHudObserver           - Spectator HUD companion (externally maintained, │
│                             versioned in its own repo)                      │
│  stats_logging.sma        - DODX weaponstats + the capture streams the      │
│                             stats daemon ingests (built from KTPAMXX source)│
│  admin.amxx               - AMXX admin-flag base (compiled from KTPAMXX src)│
│  All plugins: ktp_version_reporter — `rcon amx_ktp_versions` lists them all │
└─────────────────────────────────────────────────────────────────────────────┘
                              ↓ Uses AMXX Forwards & Natives
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 5: Game Stats Modules (AMXX Modules)                                 │
│  DODX Module         (built from KTPAMXX; ships separately from the core,   │
│                       so the two halves legitimately run different versions)│
│  Stats: dodx_flush_all_stats, dodx_reset_all_stats, dodx_set_match_id       │
│  Stats: dodx_set_stats_paused (round-freeze filtering for HLStatsX accuracy)│
│  Score persistence: dodx_get_observed_deaths, dodx_set_user_deaths,         │
│                     dodx_broadcast_scoreboard (mid-match DC/rejoin restore) │
│  Player: dodx_give_grenade, dodx_set_user_noclip, dodx_set_user_class/team  │
│  Forwards: dod_stats_flush, dod_damage_pre, dod_client_weapon_fire          │
│  Clock: dodx_get_round_time() — engine-authoritative half clock             │
│  Capture: per-shot natives (dodx_get_shot_*), control-point identity from   │
│           the game DLL, measure-only per-usercmd sensors                    │
└─────────────────────────────────────────────────────────────────────────────┘
                              ↓ Uses AMXX Module API
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 4: HTTP/Networking Modules (AMXX Modules)                            │
│  KTP AMXX Curl             - Non-blocking HTTP via libcurl + asio           │
│  Uses MF_RegModuleFrameFunc() for async processing                          │
│  2026: socket-lifecycle fix (keep-alive connection reuse), extension-mode   │
│        shutdown teardown, crash-safety guards at every C boundary           │
└─────────────────────────────────────────────────────────────────────────────┘
                              ↓ Uses AMXX Module API
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 3: Engine Bridge Modules (AMXX Modules)                              │
│  KTP-ReAPI                 - Exposes ReHLDS/ReGameDLL hooks to plugins      │
│  Extension Mode: No Metamod, uses KTPAMXX GetEngineFuncs()                  │
│  Custom Hooks: RH_SV_UpdatePausedHUD (pause HUD), RH_SV_Rcon (RCON audit)   │
│  .365: Natives_Checks sentinel + checkable RegisterHookChain returns        │
│  .368: declares the same ReHLDS API minor as the engine (version gate)      │
└─────────────────────────────────────────────────────────────────────────────┘
                              ↓ Uses ReHLDS Hookchains
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 2: Scripting Platform (ReHLDS Extension)                             │
│  KTPAMXX         - AMX Mod X fork with extension mode + HLStatsX integration│
│  Loads as ReHLDS extension, no Metamod required                             │
│  Provides: client_cvar_changed + client_infochanged forwards,               │
│            MF_RegModuleFrameFunc(), ktp_drop_client, ktp_discord.inc        │
│  2026 milestones:                                                           │
│  - JIT active fleet-wide (2026-04); async CLog writer (2.7.19)              │
│  - Extension-mode lifecycle fixes: per-map CLog::MapChange, hostname cvar   │
│    init, disconnect cleanup, changelevel-failure recovery (2.7.19-2.7.24)   │
│  - Refcounted SP forwards + CTask re-entry guard (2.7.22)                   │
│  - KTP_ExtensionShutdown export — orderly module detach at shutdown (2.7.22)│
│  - Extension-mode parity batch: auth/disconnect double-fires, cmdaccess.ini,│
│    message-send guards, Metamod-passthrough gaps (2.7.25)                   │
└─────────────────────────────────────────────────────────────────────────────┘
                              ↓ ReHLDS Extension API
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 1: Game Engine (KTP-ReHLDS)                                          │
│  Custom ReHLDS fork with extension loader + KTP features                    │
│  Provides: SV_UpdatePausedHUD hook, SV_Rcon hook, pfnClientCvarChanged,     │
│            SV_ClientUserInfoChanged (re-enabled .929, ktp_userinfo_hook)    │
│  Features: ktp_silent_pause cvar, frame profiler, async log writer          │
│  Blocked: kick, banid, removeid, addip, removeip (use .kick/.ban instead)   │
│  Profiler: 6-phase frame timing, physics sub-phases, I/O sink timing,       │
│            spike alerts ([KTP_SPIKE], [KTP_SPIKE_PHYS], [KTP_SPIKE_IO])     │
│  2026 milestones:                                                           │
│  - .925/.926: hitreg-audit instrumentation (entity + I/O sink attribution)  │
│  - .927: async log-file writer (ktp_log_async) — game thread never blocks   │
│          on the log disk again                                              │
│  - .928: KTP_ExtensionShutdown callback, ktp_extension_loaded sentinel,     │
│          RH_SV_Rcon fires on every attempt (incl. failures)                 │
│  - .929: SV_ClientUserInfoChanged hookchain re-enabled (ktp_userinfo_hook)  │
│  - .930: engine auto-bans re-armed ([KTP_AUTOBAN]) + launcher signal fix    │
│  - .931: per-phase spike counters stopped reporting one identical number    │
│  After .931 builds are numbered by commit count (3.22.0.<count>-dev):       │
│  - net: / rewind: / net_client: telemetry, sv_maxunlag_shadow,              │
│    sv_unlag_estimator, named plugin APIs ktp_rewind_v1 / _shift_v1          │
│  - door physics at high frame rate: ktp_pusher_step_hz, containment probe,  │
│    ktp_door_reversal_guard (default off)                                    │
│  - version stamp refuses a build with no usable git history                 │
└─────────────────────────────────────────────────────────────────────────────┘

                         Supporting Infrastructure:
┌─────────────────────────────────────────────────────────────────────────────┐
│  Cloud Services:                                                            │
│  - Discord Relay            - HTTP proxy for Discord API (Cloud Run)        │
│                                                                             │
│  Data Server:                                                               │
│  - KTPHLStatsX              - HLStatsX daemon with per-half stats + batching│
│                               + capture ledgers reconciled per half         │
│  - Match reports            - Generated per match, published to the league  │
│                               website                                       │
│  - KTPFileDistributor        - .NET 8 file sync daemon (SFTP distribution)  │
│  - FastDL                   - HTTPS on a hostname (nginx)                   │
│  - HLTV proxies (24)        - always-on recording + post-match demo renamer │
│  - Fleet Drift Audit        - Weekly cron, 5-category state-diff alerts     │
│  - Fleet-Health Heartbeat   - 1-min cron on each game host                  │
│  - Admin tier               - See "Admin Infrastructure" section below      │
│                                                                             │
│  SDK Layer:                                                                 │
│  - KTP HLSDK                - pfnClientCvarChanged callback headers         │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Key Innovation: No Metamod Required

| Traditional Stack                                | KTP Stack                                        |
|--------------------------------------------------|--------------------------------------------------|
| ReHLDS → Metamod → AMX Mod X → ReAPI → Plugins   | KTP-ReHLDS → KTPAMXX → KTP-ReAPI → Plugins       |
| Metamod loads AMX Mod X as plugin                | KTPAMXX loads as ReHLDS extension directly       |
| ReAPI uses Metamod hooks                         | KTP-ReAPI uses ReHLDS hookchains via KTPAMXX     |
| DODX requires Metamod for PreThink               | DODX uses SV_PlayerRunPreThink hookchain         |
| Linux requires Metamod                           | **Linux works natively**                         |

> **Why no Metamod?** Wall penetration breaks under ReHLDS + Metamod regardless of version. The discovery + debug analysis + decision record lives in [`DEVELOPMENT_HISTORY.md` → Architecture Decision Records → ADR-001](DEVELOPMENT_HISTORY.md#adr-001-eliminate-metamod-extension-mode). This file documents the resulting architecture; the ADR documents why we got here.

<details>
<summary><b>Extension Mode: How It Replaces Metamod</b></summary>

#### The Problem Metamod Solves

Metamod exists because the GoldSrc engine has a single "game DLL" slot. Without Metamod:
- Engine loads ONE game DLL (e.g., `dod.dll`)
- No way to inject additional code
- No hooks, no plugins, no AMX Mod X

Metamod intercepts this by pretending to be the game DLL, then loading the real game DLL plus plugins.

#### What KTP Extension Mode Does Instead

KTP-ReHLDS adds an **extension loading system** that runs parallel to the game DLL:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         KTP-ReHLDS Engine                                    │
│                                                                              │
│  ┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐          │
│  │  Game DLL Slot  │    │ Extension Slot 1│    │ Extension Slot 2│   ...    │
│  │    (dod.dll)    │    │   (ktpamx.dll)  │    │  (future use)   │          │
│  └────────┬────────┘    └────────┬────────┘    └─────────────────┘          │
│           │                      │                                           │
│           │    ┌─────────────────┴─────────────────┐                        │
│           │    │       ReHLDS Hookchain API        │                        │
│           │    │  (SV_ClientCommand, AlertMessage, │                        │
│           │    │   SV_DropClient, TraceLine, etc.) │                        │
│           │    └───────────────────────────────────┘                        │
│           │                      │                                           │
│           ▼                      ▼                                           │
│  ┌─────────────────────────────────────────────────────────────────┐        │
│  │                    Engine Core (sv_main.cpp)                     │        │
│  │  - Calls hookchains at key points                                │        │
│  │  - Extensions can intercept/modify behavior                      │        │
│  │  - Game DLL runs normally, unaware of extensions                 │        │
│  └─────────────────────────────────────────────────────────────────┘        │
└─────────────────────────────────────────────────────────────────────────────┘
```

#### Extension Loading Sequence

**1. Game DLL loads first, untouched.** `LoadEntityDLLs()` loads `dod.so`/`dod.dll` via the standard `GiveFnptrsToDll` handshake. DoD receives the *original* engine function table — no wrapper in the chain, which is the whole point (wall penetration works).

**2. Extensions load immediately after** (`LoadExtensionDLLs()`, called at the end of `LoadEntityDLLs()`, once per process). The engine opens `<gamedir>/addons/extensions.ini` (with a bare `addons/extensions.ini` fallback), skips `;` / `#` / `//` comments, and resolves each non-absolute line against the game directory. For each entry it `dlopen`s the DLL and calls the **same entry point a game DLL has**:

```cpp
// The extension entry point is GiveFnptrsToDll — identical to a game DLL's.
// The engine hands the extension the real enginefuncs_t + globalvars_t.
void GiveFnptrsToDll(enginefuncs_t* pengfuncsFromEngine, globalvars_t* pGlobals);

// Optional second export: the engine merges the extension's NEW_DLL_FUNCTIONS
// entries into its own table — but only for slots the game DLL left empty
// (pfnClientCvarChanged, pfnCvarValue2, pfnGameShutdown, ...).
int GetNewDLLFunctions(NEW_DLL_FUNCTIONS* pFunctionTable, int* interfaceVersion);
```

That merge rule is how KTPAMXX receives `pfnClientCvarChanged` (the real-time cvar callback) without touching anything the game DLL provides: DoD doesn't implement that slot, so the extension's implementation fills it.

**3. Inside its `GiveFnptrsToDll`, KTPAMXX bootstraps in two stages:** it acquires the ReHLDS API (the standard `CreateInterface` export, interface `VREHLDS_HLDS_API_VERSION001`, version-checked) and registers a handful of bootstrap hookchains — then defers full initialization (modules, plugins, forwards) to the `SV_ActivateServer` hook, after the engine has merged the game DLL's user-message registrations. The Layer 2 section covers why that ordering matters.

**4. Verification.** Every fully-loaded extension increments the `ktp_extension_loaded` cvar (set via `Cvar_DirectSet` as the *last* step of a successful load, so failures never count). A missing config or failed load is deliberately non-fatal — the server boots as plain HLDS — which is why deploy scripts assert `ktp_extension_loaded >= 1` after every restart.

#### What Extensions Can Do (That Metamod Did)

| Metamod Capability | Extension Mode Equivalent |
|-------------------|---------------------------|
| Hook engine functions | ReHLDS hookchains |
| Hook game DLL functions | ReHLDS hookchains (limited) |
| Load plugins | KTPAMXX module system |
| Intercept messages | `PF_RegUserMsg_I` hookchain (ID capture) + `IMessageManager` per-message hooks (content) |
| Modify client commands | `SV_ClientCommand` hookchain |
| Track connections | `ClientConnected` hookchain |

#### Linux Support: Why Extension Mode Matters

**The Linux Problem:**
- Linux game servers need plugins for competitive play
- AMX Mod X on Linux traditionally requires Metamod
- Metamod + ReHLDS + DoD = broken wall penetration
- **Result:** No viable Linux competitive servers

**The Extension Mode Solution:**
- KTPAMXX loads as ReHLDS extension (no Metamod)
- ReHLDS provides all necessary hookchains
- DoD loads directly (no wrapper DLL)
- **Result:** Full Linux support with working gameplay

```bash
# Linux server setup (extension mode)
rehlds/
├── hlds_linux
├── engine_i486.so          # KTP-ReHLDS engine
├── dod/
│   ├── dlls/
│   │   └── dod.so          # Original game DLL (no wrapper!)
│   └── addons/
│       ├── extensions.ini  # Lists addons/ktpamx/dlls/ktpamx_i386.so
│       └── ktpamx/
│           ├── dlls/
│           │   └── ktpamx_i386.so   # Loaded as extension
│           └── modules/
│               ├── reapi_ktp_i386.so
│               └── dodx_ktp_i386.so
```

</details>

---

## Component Documentation

### Layer 1: KTP-ReHLDS (Engine)

**Repository:** [github.com/afraznein/KTP-ReHLDS](https://github.com/afraznein/KTP-ReHLDS)
**Version:** see the fleet version table (private ops doc) — the single home for what is fleet-live, verified by binary checksum. Not duplicated here: a copy in this guide only rots.
**License:** MIT

> **Version identity note:** the version string is generated at build time as `3.22.0.<git commit count>-dev` (`rehlds/version/appversion.sh` writes `appversion.h`; a `+m` suffix marks a modified tree). `.931` was the last cut given a hand-assigned CHANGELOG version; later builds are named by the generated number and their changes sit under `[Unreleased]`. The number is a label, not an identity: deployments are verified by binary checksum, and the checksum is not reproducible (the build bakes a build-id and `__DATE__`), so to learn what a binary is, read the commit out of it (`grep -a -o 'ReHLDS/commit/[0-9a-f]*' engine_i486.so`) and derive the number with `git rev-list --count <commit>`. See Build Provenance below for why the version step refuses a build that cannot determine its commit.

<details>
<summary><b>Core Engine Features</b></summary>

#### Extension Loading System

The loader lives in `sys_dll.cpp` (`LoadExtensionDLLs`, `LoadExtensionDll`) and runs at the end of `LoadEntityDLLs()` — after the game DLL is up, once per process. Mechanics that matter to an operator or maintainer:

| Behavior | Detail |
|----------|--------|
| Config path | `<gamedir>/addons/extensions.ini` (resolved against `com_gamedir`), with a working-directory `addons/extensions.ini` fallback |
| Line syntax | One DLL path per line, resolved relative to the game directory unless absolute; comments are `;`, `#`, or `//` (a two-character slash test, deliberately — a lone leading `/` is an absolute Unix path, and an earlier single-slash comment check silently skipped those entries) |
| Entry point | `GiveFnptrsToDll(enginefuncs_t*, globalvars_t*)` — the standard game-DLL handshake, looked up with `dlsym`. No custom export needed to *be* an extension |
| Optional export | `GetNewDLLFunctions` — merged into the engine's `NEW_DLL_FUNCTIONS` table only for slots the game DLL didn't fill (this is how `pfnClientCvarChanged` reaches the engine) |
| Failure mode | Missing config, failed `dlopen`, or missing entry point prints one console line and returns — **never fatal**. The server continues as effectively vanilla HLDS |
| Named plugin APIs | `LoadExtensionDLLs` first calls `KTP_RewindRegisterApi()`, which registers the engine's own named APIs (`ktp_rewind_v1`, `ktp_rewind_shift_v1`) through `Rehlds_RegisterPluginApi` before any extension can look one up (see Lag Compensation) |
| Verification | `ktp_extension_loaded` cvar counts fully-loaded extensions; incremented as the final step of a successful load, never reset. Deploy scripts assert `>= 1` over rcon after every start |

The non-fatal failure mode is a deliberate trade: a competitive server that boots without its match stack is recoverable; one that refuses to boot at 03:00 with nobody watching is not. The cost is that the failure is *quiet* — a wrong path in `extensions.ini` produces a server with no wall-penetration fix, no cvar enforcement, and no match handler, distinguishable only by the sentinel cvar. That exact misconfiguration shipped in five different docs before being caught, which is why the sentinel exists and why the restart script asserts it.

**What loading as an extension enables:**
- KTPAMXX runs inside the ReHLDS process with the real engine function tables
- Full access to ReHLDS hookchains and the ReHLDS API
- Cross-platform operation (Windows + Linux)
- No Metamod DLL anywhere in the chain

#### Hookchain Model

Hookchains are ReHLDS's interception primitive, and everything above Layer 1 hangs off them. The implementation (`hookchains_impl.cpp`) is small and worth understanding exactly:

- Each hookable engine function has a **registry**: a fixed array of up to 19 hook pointers plus parallel priorities, insertion-sorted at registration (duplicate registration or overflow is a hard `Sys_Error` — fail loud at startup, not quietly at dispatch).
- The engine call site invokes `registry.callChain(EngineFunc_Internal, args...)`. Each registered hook receives a chain object; calling `chain->callNext()` proceeds down the array. When the hooks run out, the **terminal function** — the engine's own implementation, supplied per call site — runs. A hook that returns without calling `callNext()` supersedes the engine behavior entirely.
- With zero hooks registered, `callChain` still runs the terminal. This detail is load-bearing twice over in this stack: it means an unused hookchain costs one indirect call, and it is why re-enabling a hookchain call site *alongside* a surviving direct call double-dispatches (the `SV_ClientUserInfoChanged` story below).
- Registries self-register into a process-wide intrusive list at construction, which is what lets `KTP_ClearAllHooks()` wipe every chain in one walk at shutdown (see Shutdown, below).

Consumers get to the hookchains through the ReHLDS API: `CreateInterface("VREHLDS_HLDS_API_VERSION001")` on the engine binary, a major/minor version check, then `GetFuncs()` (engine function table, including `SetServerPause`) and `GetHookchains()`.

**ABI contract.** `IRehldsHookchains` is pure-virtual and consumers call `vtable[N]` with `N` fixed at compile time, so a layout mismatch between engine and module is a silent wrong-virtual-call, not a load failure. The fork's table differs from upstream's (`SV_UpdatePausedHUD` is inserted mid-table and the KTP hooks are appended), which is why `REHLDS_API_VERSION_MINOR` was raised from upstream's 15 to 16 in August 2026. The version check is one-directional — it refuses a module newer than the engine, never the reverse — so a change to `rehlds_api.h` activates modules first, and a layout change ships engine, KTPAMXX core, ReAPI and DODX in one wave. The header exists in three copies (engine, KTP-ReAPI mirror, and a deliberately shorter bundled copy in KTPAMXX that DODX compiles against); the engine's CI byte-diffs the mirror and index-checks the bundled copy per ordered surface (`.github/scripts/rehlds_api_prefix.py`). New engine-to-module surfaces that do not need a hookchain go through named plugin APIs instead (`RegisterPluginApi` / `GetPluginApi`), which touch no vtable and need no version bump.

#### Selective Pause System

Standard GoldSrc pause freezes everything, including the server's ability to talk to clients. KTP's pause is selective, and the mechanism is a small sleight of hand in `SV_Frame_Internal`:

1. A plugin pauses via the ReHLDS API's `SetServerPause(true)` (exposed to Pawn as ReAPI's `rh_set_server_pause`). This sets `g_psv.paused` and broadcasts pause state. It works regardless of `pausable 0` — players can't pause, plugins can.
2. Each frame, the engine captures "should we simulate?" from the pause flag, then **temporarily clears the flag for the rest of the frame**. That keeps every non-simulation subsystem running normally: packet reading, command processing (so `.resume` still works), timeout checks, client message sends, Steam callbacks.
3. In place of `SV_Physics()`, the paused branch runs only the game DLL's `pfnStartFrame` and the `SV_UpdatePausedHUD` hookchain. `g_psv.time` never advances — entities, projectiles, and player movement are frozen because game time is frozen.
4. At end of frame the pause flag is restored — *unless* a plugin changed pause state mid-frame, which the engine detects via a sentinel and honors instead of clobbering.
5. Pause transitions force a few full (nodelta) client updates so clients don't interpolate across the discontinuity.

| Frozen | Still running |
|--------|---------------|
| Physics (`SV_Physics()` skipped) | Network I/O (read + send) |
| Game time (`g_psv.time`) | Chat and client commands |
| Player movement, projectiles | HUD messages (the countdown display) |
| Entity thinking | RCON, Steam callbacks, timeouts |

The `SV_UpdatePausedHUD` hookchain (a no-arg void chain whose terminal is an empty function) fires every frame in the paused branch. ReAPI forwards it to plugins as `RH_SV_UpdatePausedHUD`, and KTPMatchHandler uses it to render a live MM:SS countdown while the game is frozen — the feature that motivated the custom hook in the first place.

#### Silent Pause Mode (v3.22.0+)

`ktp_silent_pause` controls whether clients are told about the pause at all:

| Value | Behavior |
|-------|----------|
| `0` (default) | Normal - clients receive `svc_setpause`, see the engine "PAUSED" overlay |
| `1` | Silent - the broadcast is skipped entirely; only the plugin's HUD shows pause state |

KTPMatchHandler sets `ktp_silent_pause 1` before pausing, so players see the custom countdown HUD instead of the engine's blocky overlay. One subtlety, fixed in v929: the mode is **latched per pause episode** — `SV_BroadcastPauseState` samples the cvar on the pause edge and reuses that decision for the paired unpause. Without the latch, flipping the cvar mid-pause could strand clients on the overlay (loud pause, silent unpause) or send a stray `svc_setpause 0`.

#### Frame Profiling System (v3.22.0.904+)

Low-overhead profiling built into the engine for diagnosing performance issues on live production servers.

**CVars:**

| Cvar | Default | Description |
|------|---------|-------------|
| `ktp_profile_frame` | `0` | Enable/disable frame profiling |
| `ktp_profile_interval` | `10` | Seconds between summary logs |
| `ktp_profile_spike_threshold` | `5.0` | Log `[KTP_SPIKE]` alert when any frame exceeds this ms (0 = disabled) |
| `ktp_profile_steam_detail` | `0` | Granular Steam_RunFrame() sub-timing |
| `ktp_profile_spike_phase_share` | `0.25` | Minimum share of a spike frame a phase must hold before its per-phase detail line prints (v931) |
| `ktp_profile_net` | `1` | Sub-toggle for the network / lag-compensation records (`net:`, `rewind:`, `net_session:`, `net_client:`); only suppresses the lines, and only matters while `ktp_profile_frame` is on |

None of these persist by themselves. `FCVAR_ARCHIVE` has no effect in a dedicated-server (`SWDS`) build — its only reader is compiled out — and a `changelevel` re-execs the server config, silently discarding a value set over rcon. A cvar meant to stay set goes in the instance's config file.

**6-Phase Frame Timing:**

Each `SV_Frame_Internal()` call is broken into six phases:

| Phase | Function | What It Measures |
|-------|----------|-----------------|
| `read` | `SV_ReadPackets` | Network input, packet parsing |
| `phys` | `SV_Physics` | Game simulation, plugin hooks |
| `misc1` | `SV_RequestMissing` + `SV_CheckTimeouts` | Resource requests, timeout checks |
| `send` | `SV_SendClientMessages` | Network output to clients |
| `post` | Pause restore + `SV_GatherStatistics` | Post-frame housekeeping |
| `steam` | `Steam_RunFrame` | Steam callbacks, packet send |

**v3.22.0.912 additions:**
- Physics sub-phase timing — separates `pfnStartFrame` (AMXX plugins + game DLL) from entity physics loop
- Per-client send timing — identifies the worst (slowest) client each frame
- Profiler overhead optimization — eliminated 10,000+ cache-dirtying writes/sec on production by gating globals behind profiling flag, consolidated cvar dereferences into single `g_ktp_profiling_enabled` global

**Later evolution (v3.22.0.917 → .931):**
- `[KTP_SPIKE_PHYS]` (v917) — fires *on* a physics spike frame with per-frame sub-phase times (`startframe`, `entloop`, pause-path phases), instead of relying on a periodic sample that's stale by spike time
- `[KTP_SPIKE_IO]` (v926) — attributes I/O time on spike frames per sink: the UDP logaddress send (`logaddr=`) vs the log-file disk write (`file=`). This split is what proved the log *disk write* was the blocking sink behind the fleet's 50-165ms frame stalls (see the async log writer below)
- `[KTP_PROFILE] io:` interval line — worst-case per-sink I/O timing per interval, plus async-writer health fields (`fileq_worst=`, `logq_drops=`, `ctl_drops=`, `writer_alive=`)
- `phys_detail` → `phys_detail_peak` (v929) — the periodic physics detail line now reports interval *peaks* rather than the last frame's instantaneous values, so it's useful for spike attribution
- Per-frame `getrusage` snapshot gated on `ktp_profile_spike_threshold > 0` (v929) — removes the one real syscall from the profiling hot path when spike alerts are off
- `[KTP_SPIKE_SEND]` / `[KTP_SPIKE_STEAM]` per-phase detail lines (v930), completing on-spike attribution for all four heavyweight phases
- Per-phase detail lines gated on phase share (v931, `ktp_profile_spike_phase_share`) — before this, every spike emitted every per-phase line unconditionally, so the aggregated per-phase counters were four copies of the same number and could not attribute anything. The counters change meaning at this boundary: "spikes" before, "spikes this phase was material in" after — the two are not comparable across it. The umbrella `[KTP_SPIKE]` line still carries every phase on every spike, so gated-out detail loses no data. The lesson baked into the release checks: a presence census (`> 0`) cannot detect a degenerate counter — that takes an equality check across columns

**Summary log output (every N seconds):**
```
[KTP_PROFILE] frames=9823 fps=982.3 edicts_max=156
[KTP_PROFILE] avg: read=0.120ms phys=0.450ms misc1=0.005ms send=0.080ms post=0.003ms steam=0.010ms full=0.680ms
[KTP_PROFILE] peak: read=0.450ms phys=1.200ms misc1=0.020ms send=0.300ms post=0.010ms steam=0.050ms full=2.100ms
[KTP_PROFILE] gap=0.000ms (full - sum of phases)
[KTP_PROFILE] phys_detail_peak: startframe=0.350ms entloop=0.100ms
[KTP_PROFILE] io: logprintf_worst=0.020ms conprintf_worst=0.015ms logaddr_worst=0.010ms file_worst=0.004ms fileq_worst=0.003ms logq_drops=0 ctl_drops=0 writer_alive=1 condbg_drops=0
[KTP_PROFILE] send_detail_peak: worst_client=5(PlayerName) time=0.280ms clients_sent=12
[KTP_PROFILE] interframe: avg=1.000ms peak=1.350ms
```

The same interval block then carries the network, rewind and pusher records described under Network and Lag-Compensation Telemetry and Pusher (Door) Physics below. The `_detail` lines name a client by slot from a persistent name array, so a client who left mid-interval can print a stale name.

**Spike alert output (immediate, rate-limited to 1/sec):**
```
[KTP_SPIKE] full=12.340ms read=0.150ms phys=0.500ms misc1=0.010ms send=0.100ms post=0.005ms steam=11.500ms gap=0.075ms
```

#### Async Log-File Writer (v3.22.0.927+)

The 2026 hit-registration audit traced the fleet's worst remaining frame-stall class (50-167ms freezes, including during prime-time matches) to `Log_Printf`'s synchronous log-file append: ext4 journal commits on consumer SSDs could block the game thread for over 100ms per write. The UDP logaddress sink measured harmless everywhere; the disk write was the problem.

v927 moves the log file onto a dedicated writer thread:

| Aspect | Behavior |
|--------|----------|
| `ktp_log_async` cvar | Default `1`. `0` restores the exact synchronous legacy path. Read only inside `Log_Open`, so the mode latches per log-file session and a flip takes effect at the next map |
| Game thread | Enqueues formatted lines (one 1KB slot each) into a fixed 2048-slot ring under a mutex held only for the copy — microseconds, never blocks |
| Writer thread | Owns the log `FILE*` via plain stdio (never the engine FS layer, which isn't thread-safe against main-thread map loads). `setvbuf` line-buffered, so each line reaches the kernel in one write — a crash loses at most the in-flight line |
| Full queue | An ordinary line is dropped and counted (`logq_drops=`) — never blocks the frame |
| Open/close | Queued as control ops so rotation ordering across map changes is preserved. v928 gives control ops a bounded (~500ms) retry instead of drop-on-full: a dropped OPEN would mean a whole map's log silently never exists, and a dropped CLOSE+OPEN pair would land the new map's lines in the old map's file. Exhausted retries hit a dedicated `ctl_drops=` counter, expected to read 0 forever |
| Flushing | `fflush` runs only when the queue drains, off-lock — a stalled flush can't back-pressure the enqueue path |
| File handoff | `Log_Open` still creates the file through the FS layer (correct search path), then resolves the on-disk path and hands it to the writer; console confirms with `(async)` on the log-open line |
| Failure | A failed write closes the file so later lines hit the *counted* drop branch instead of vanishing; thread creation uses `pthread_create` directly (the engine builds with `-fno-exceptions`, so a throwing `std::thread` constructor would terminate the process) with a synchronous fallback |
| Health | Writer ticks a heartbeat per op; `writer_alive=` on the `io:` profile line reads 0 only if work is pending and nothing was processed for a whole interval |
| Shutdown | `Host_Shutdown` signals stop; the writer's exit condition is *queue empty and stop requested*, so the backlog drains fully before the join |

**The console debug log (`qconsole.log`) is a separate sink and is not on the ring.** `Con_DebugLog` still writes synchronously on the game thread (`conprintf_worst=` on the `io:` line is its timer; `file_worst=` is the server log). What changed in October 2026 is thread safety: the Steam background thread can reach `Con_Printf` through `NET_SendPacket`'s failure path, and with `-condebug` that used to land in a shared static buffer and a re-openable cached handle. The format buffer is now on the stack, the handle is opened once on the game thread and published atomically, and it is never closed or reopened. A print from another thread before the handle exists is refused, and that refusal, a failed open and a failed write are all counted on `condbg_drops=`. Opening stays on the game thread because the engine filesystem layer is not safe against map loads; writing through the already-open handle is plain stdio. A CI job (`.github/scripts/con_thread_safety.py`) checks these invariants structurally, including that nothing the Steam thread reaches calls a console print, and self-tests by mutating the real sources.

Log file content and line ordering are identical in both modes. KTPAMXX gained the same treatment for its own log paths in 2.7.19 (`amxx_log_async`), which together with v927 eliminated the 100ms+ game-thread stall class outright — fleet spike telemetry shows the class *ceased* the night the pair activated, not shrank.

#### Extension Shutdown Callback (v3.22.0.928+)

In extension mode, nothing used to call module detach at full server shutdown: `Meta_Detach` is Metamod-only, and the engine's `ReleaseEntityDlls()` only calls the single `pfnGameShutdown` slot before dlclosing everything. Modules dlopened inside KTPAMXX (dodx, reapi, amxxcurl) got no teardown until exit-time static destructors ran — after KTPAMXX's `MF_*` function surface was already unmapped. That ordering was the root cause of a recurring shutdown segfault class (see DEVELOPMENT_HISTORY, July 2026).

The v928 shutdown sequence in `ReleaseEntityDlls()` (invoked from `Host_Shutdown`):

1. Game DLL gets its normal `pfnGameShutdown`.
2. **For each extension DLL still mapped**, dlsym an optional `void KTP_ExtensionShutdown(void)` export and call it. Absent export = silent no-op, so the engine change shipped before any extension implemented it. The documented contract for implementors: commands, cvars, and networking are already shut down at this point — the callback may log, detach, and free, but must not touch those subsystems; and a DLL listed twice in `extensions.ini` gets the callback twice.
3. **`KTP_ClearAllHooks()`** — walks the process-wide registry list and zeroes every hookchain's hook array before any `dlclose`, so no chain can dispatch into an unmapped module regardless of what extensions did or didn't clean up. (The registry destructor unlinks nodes from that list precisely so this walk can't touch freed memory — message-hook registries are created and destroyed at runtime.)
4. The dlclose loop.

KTPAMXX 2.7.22+ exports `KTP_ExtensionShutdown` and runs the full module-detach cascade — so `OnAmxxDetach` now genuinely runs at every shutdown, fleet-wide, with belt-and-suspenders guards remaining module-side for unknown exit paths.

v928 also added the **`ktp_extension_loaded` sentinel cvar** described under Extension Loading System.

#### RCON Audit Completeness (v3.22.0.928+)

The `RH_SV_Rcon` hookchain — `(const char* command, const char* from_ip, bool is_valid)` — originally fired only on successful rcon commands with `is_valid` hardcoded true. v928 makes it fire on **every** attempt with the real validity, so failed attempts (bad password, banned, no privilege) reach KTPAdminAudit and Discord too. Design details:

- The audited command string is extracted past the `rcon <challenge> <password>` tokens, so **the password never reaches any hook**; a malformed packet audits as `""`.
- Failure audits fire *before* the engine's packet-redirect window opens. Inside that window, anything a handler printed would be transmitted back in the reply to the (unauthenticated) sender — the ordering keeps handler output out of a prober's hands.
- Failure audits are throttled to one per second globally. That global cap is the real guard; the per-source suppression tier is best-effort by design.
- Successful commands execute inside the redirect (output goes to the authenticated sender), with a flag set so commands can detect rcon origin.

#### Blocked Console Commands

`kick`, `banid`, `removeid`, `addip`, and `removeip` are neutered at the top of their engine handlers: each prints a redirect notice ("use `.kick`/`.ban` in-game"), logs the blocked attempt with its arguments, and returns before the stock code. Because the block is inside the handler rather than at registration, it covers every path — console, rcon, and command-buffer injection alike. The rationale: an engine-level kick is untraceable, while the in-game path (`ktp_drop_client` through KTPAdminAudit) attributes and Discord-audits every action. The engine's own rcon-abuse auto-ban still calls `addip` internally and now hits the same block — accepted, since the failure-audit chain covers that case.

#### Frame Pacing & Sleep Modes

A 1000Hz dedicated server spends most of every millisecond deciding how to wait. The engine offers a ladder of `-pingboost` sleep strategies (`usleep`, `setitimer`+`pause`, `select`, socket-`select`, and `-pingboost 4`: no sleep at all — the loop spins and `Host_FilterTime` alone gates frame execution, ~999fps at 100% of a core). The fleet runs `-pingboost 2` plus the KTP addition, **`-absgrid`**:

- Instead of "sleep 1ms from now" each iteration (whose wake jitter accumulates), the loop maintains an absolute target on a 1ms grid and sleeps with `clock_nanosleep(TIMER_ABSTIME)`. Frame work time is absorbed into the next sleep; an overrun skips the sleep and the grid catches up without accumulating debt.
- `Host_FilterTime` then decides whether an iteration runs a frame: a frame runs only if at least `1.0/sys_ticrate` has elapsed. Two KTP fixes here: the stock formula that capped servers at `sys_ticrate - 1`, and a 1ns tolerance on the comparison (an absolute-time grid lands deltas *exactly* on the boundary, where strict IEEE 754 comparison rejected ~2% of frames and capped fps at ~979).
- The counterintuitive fleet setting is **`sys_ticrate 1500` on a 1000Hz grid**: frame rate is min(loop cadence, ticrate gate), so setting the gate's minimum period (0.667ms) safely below the grid interval (1ms) makes *every* grid wake pass the gate. The grid, not the gate, becomes the limiter, and fps converges on a clean ~999-1000 at no measurable CPU increase. At `sys_ticrate 1000` under `-absgrid` the gate rejected about 31% of grid frames and the canary ran near 690fps; the ~24fps fleet lift (item 4 under Netcode & performance engineering) is measured against the earlier `select`-sleep baseline, not against that.
- `sys_ticrate` is therefore a frame-*rejection* gate, not the loop rate: `Host_FilterTime` discards an early frame, it does not schedule one. Changing the cvar does not change `host_frametime` for frames already passing the gate; the loop period comes from the launcher's sleep mode.
- `-absgrid` and its diagnostic companion `-absgrid_probe` (a per-iteration histogram logged as `[KTP_ABSGRID_PROBE]`) are parsed by the launcher (`hlds_linux`, `dedicated/src/sys_linux.cpp` and `sys_ded.cpp`), not by `engine_i486.so`. `-absgrid` is opt-in and only takes effect with `-pingboost 2`; both are launch parameters, so they change at a restart and cannot be set over rcon.

#### SV_ClientUserInfoChanged Re-enable (v3.22.0.929)

The `SV_ClientUserInfoChanged` hookchain call site had been disabled since December 2025 — it was added already commented out, so in extension mode the game DLL was called directly and KTPAMXX's `client_infochanged` forward never fired. Practical effect: `get_user_name()` returned the connect-time name for the life of a session, which was the root cause of every "stale name after a rename" report (kick menus, ready/confirm text, Discord embeds).

v929 re-enables the hookchain behind `ktp_userinfo_hook` (default `1`), implemented as an if/else so each name change dispatches to the game DLL exactly once on either branch. The cvar is read per userinfo update — `ktp_userinfo_hook 0` is a live rollback with no map change or binary swap.

#### Engine Auto-Bans Re-armed (v3.22.0.930)

The KTP policy block on the `addip` console command (added to stop untraceable operator IP bans) had a side effect nobody noticed for months: ReHLDS's own protections — rcon brute-force banning, the stringcmd/movecmd flood limiters, the decompression punish — all reached the filter list by shelling out to that same blocked command. Every one of them was a silent no-op: console and log printed `Banned...`, no filter entry was ever added, and the offender reconnected instantly.

v930 splits policy from mechanism: the protections call an internal entry point directly, while `addip`/`removeip` from the console stay refused. Each auto-ban now logs a `[KTP_AUTOBAN]` line with address and duration — a mechanism that can permanently ban an IP should not be silent. Deliberately, auto-bans do **not** run the client kick sweep: every caller already drops its own offender, and running the sweep inline would have aliased two engine globals (`net_from` is passed to `SV_Rcon` by pointer) and misattributed the rcon audit to an innocent player.

Two operational caveats worth knowing before tuning the related cvars: `sv_rcon_banpenalty 0` (the default) means *permanent*, and the ban is keyed on the base address with the port stripped while the failure tracking is per address+port — so one misbehaving tool can ban its whole host. The command-rate limiters (`sv_rehlds_movecmdrate_*`, `sv_rehlds_stringcmdrate_*`) follow the convention that a threshold `<= 0` disables that check, and their `*_punish` cvars select a kick when negative and an auto-ban when zero or positive. Until November 2026 the *average* checks tested the *burst* cvar for that off switch, so zeroing a `max_avg` cvar armed a compare-against-zero that removed every active client, and zeroing a `max_burst` cvar disabled both checks; each guard now reads its own cvar. The limiter is handed `numcmds + net_drop`, so a client returning from a long stall can exceed it without any flood.

The same cut fixed the launcher (`hlds_linux`): every signalled stop had been segfaulting on the way down. That fix ships in the launcher artifact, not the engine `.so` — the one recent cut where a wave carries two binaries.

#### Lag Compensation Configuration

The fleet runs `sv_unlagsamples 1` (the engine default) since 2026-06-11. Higher values look attractive on paper but rest on a wrong premise: the client frame buffer advances per *client packet* (~100/s), not per server frame, so 20 samples meant ~200ms of latency smoothing and a jitter-guard window in which a single ping spike silently disabled lag compensation for subsequent shots. Engine telemetry added in v925 validated the change (`guard_zero=0` fleet-wide) before the instrumentation was retired in v926. Two cautions when reading that result: at `sv_unlagsamples 1` the jitter guard compares one sample with itself and can never fire, so `guard_zero=0` is guaranteed by construction and says nothing about the network; and the values between 1 and 20 were never explored.

The rewind ceiling is `sv_maxunlag`. The engine default is `0.5`; the shipped server config sets `0.3`, and the fleet runs that.

| Cvar | Default | Purpose |
|------|---------|---------|
| `sv_unlagsamples` | `1` | Packets averaged for the rewind latency. Do not raise (above) |
| `sv_maxunlag` | `0.5` | Ceiling on rewind depth, seconds. A rewind whose latency is at or over it is clamped and lands short of where the client shot |
| `sv_maxunlag_shadow` | `0.0` (off) | Measure-only candidate ceiling. Reports on the `net:` line how many rewinds that ceiling would have placed elsewhere (`shadow_hits`) and the worst divergence (`shadow_worst`). Arithmetic on values the live pass already computed; no second rewind, no behaviour change |
| `sv_unlag_estimator` | `0` | Alternative latency estimate for the rewind, for A/B use only (below) |

**`sv_unlag_estimator`.** At `sv_unlagsamples 1` the rewind depth is one packet's `ping_time`, so it follows every spike, and a client whose round trip fits inside one update interval computes a non-positive ping on many packets and is rewound by nothing. With the cvar at `1`, `SV_CalcClientTime` takes one sample per acknowledged frame (at its first ack), uses the median of the last five positive samples, keeps the last good value instead of returning 0, and moves at most 20 ms per packet toward the median; `sv_unlagsamples` and its jitter guard are ignored. At `0` the function is the stock one, and the `OffPathIsTheOriginalFunction` unit test holds that against a verbatim copy of the pre-change function — edit that copy in the same change as any edit to the stock body. On an instance with the estimator on, `latzero`, `latency_worst`, `jitter_worst`, `subinterval` and the `rewind:` depth fields describe the estimate and not the network, so comparing them across an A/B pair measures the estimator against itself. Judge a pair by within-shooter hit share only.

**Per-shot rewind record (`ktp_rewind_v1`).** `SV_SetupMove` writes one current-rewind record on every exit — owner slot, flags, `depth_ms` (how far it rewound, after the clamp) and `want_ms` (the same arithmetic before the clamp) — and `SV_RestoreMove` closes it. Every usercmd in the packet runs between the two, so a module reading the record from a command's PreThink reads the rewind that command's traces ran against. A fakeclient never reaches `SV_SetupMove`. The write is unconditional (not behind profiling). Flag bits: attempted, reached (history reached the target time), clamped (pre-clamp latency `>= sv_maxunlag`), hardcap (raw latency over the fixed 1.5 s cap), pushed, estimator on, interp adjusted.

The record is exposed as a named plugin API, not through `rehlds_api.h`: the struct lives in `rehlds/public/rehlds/ktp_rewind_api.h` with a leading `size` and one function, `GetCurrent(slot, out)`, and a module fetches it with `GetPluginApi("ktp_rewind_v1")`. No vtable slot and no API version bump, so engine and module deploy in either order and a module on an older engine reads NULL. **The name is the version: a layout change is registered as a new name, never an edit.** `ktp_rewind_shift_v1` (`ktp_rewind_shift_api.h`) follows the same rule and adds `GetTargetShift(shooter, target, &units)` — how far the open rewind moved a given target from its true origin. Both headers are byte-mirrored into KTPAMXX and CI diffs them. DODX is the consumer; it stamps the values onto logged shots.

#### Network and Lag-Compensation Telemetry (post-v931)

Every earlier profiling record measured CPU time the server spent. These measure whether packets arrived and whether the rewind that judges a shot happened. All are gated on `ktp_profile_frame` plus `ktp_profile_net`, exclude fakeclients and HLTV proxies, and keep per-client state in parallel arrays (`client_t` is ABI-exposed and gains no field). The sampling code is in `ktp_nettelemetry.h` so the proxy exclusion and bounds are unit-tested. **New fields are always appended, never inserted or renamed** — downstream parsers are not end-anchored and rely on that.

| Record | Emitted | What it answers |
|--------|---------|-----------------|
| `net:` / `net_detail:` | Every interval | Network state per interval: `lagcomp_off` (clients whose own shots get no rewind because `cl_lw`/`cl_lc` are off), `ignorecmd_hits` (clock-window penalty seconds), `drops` (raw sequence gap), `latzero` (packets with no usable ping sample), `subinterval` (round trip fit inside one update interval), `connecting` (slots still loading, excluded from the latency fields), `synth_ms` (movement run from stale input or skipped), choke/loss peaks, `maxunlag_hits` / `maxunlag_excess_worst`, the shadow-ceiling fields, interp cap/floor counts, `updates` (client updates actually sent), and `lat_pop` / `jit_pop` population buckets. `net_detail:` names the worst slot for each with its own count |
| `rewind:` / `rewind_detail:` | Every interval | Rewind outcome: `attempts`, `miss` (frame history could not reach the target time — nothing is rewound for that packet), `skip` (targets dropped from an otherwise good rewind; per shooter-packet per target, so read it against `attempts`), `depth_worst`, `dist_worst`. Detail slots name the shooter |
| `net_session:` | At disconnect | One connection's totals and latency/jitter/loss averages, emitted from the drop path before the name is cleared. Starts at `SV_ConnectClient`, not `SV_New_f` (which re-runs every map) |
| `net_client:` | On `ktp_net_flush`, and at disconnect | One client's slice since connect or the last flush: `usercmd.msec` percentiles (the client's own frame time, measured server-side), move-packet arrival-gap percentiles with an exact `arr_max` and a `stalls=` count, ack-gap percentiles (`ack_*`, how long between the client acknowledging successive updates), `stale_delta`, interp rewrites. A slice with no packets still prints, so a stalled client leaves rows and not a hole |

`ktp_net_flush [match] [half]` is a server command a match plugin issues at match and half boundaries (and periodically in a live half); it prints one `net_client:` line per connected human under that label and restarts every slot. It gates on *connected*, not *active*, because the half-end flush runs after the level change has inactivated every client. A disconnect prints the departing client's slice with a trailing `end=disconnect reason=<string>`; `reason=` is last by contract.

Reading traps worth knowing: `latzero`, `latency_worst` and `jitter_worst` changed meaning when `subinterval` and `connecting` were split out, so their series are not comparable across that build; the engine reports whether the rewind happened, not whether a bullet hit (the trace is the game DLL's); and client updates are quantised to whole frames, so on a 1 ms grid a requested `cl_updaterate 102` is delivered as a steady 100 per second — `updates_worst_n` over the interval is the measured rate.

#### Pusher (Door) Physics at High Frame Rates

Doors, buttons and other `MOVETYPE_PUSH` entities move by `host_frametime` every server frame. At ~1 ms frames that exposes behaviour a 100 fps server never showed, and the engine carries four opt-in mechanisms for it, all in `sv_phys.cpp`, all default off with the off path equal to upstream:

| Cvar | Default | Mechanism |
|------|---------|-----------|
| `ktp_pusher_clock_quantize` | `0` | A pusher's `ltime` is a float advanced by `movetime` while the push distance uses the unrounded `movetime`. Past a few hundred seconds of clock the two diverge by a fixed ratio per frame, so a door reaches its think time off the planned angle and the game snaps it there without pushing anyone. `1` quantizes `movetime` to what the clock can represent (`KTP_PusherClockStep`) so distance and clock agree. The `volatile` store in that function is the mechanism: on this 32-bit x87 build the plain two-line form compiles to nothing |
| `ktp_pusher_step_hz` | `0` | `SV_Physics_Pusher` banks frame time per pusher and pushes only when `1/hz` seconds have accumulated, so at `100` a door steps as it did on a 100 fps server while everything else stays on the frame grid. A think that falls inside the banked time lands on `thinktime` as upstream does. The bank is keyed on edict slot, `serialnumber` and `spawncount` and cleared whenever the cvar reads `0` |
| `ktp_pusher_contain_report` | `0` | Report-only probe. When a moving pusher parks, each connected client's hull is clipped against that pusher alone (`SV_ClipMoveToEntity`, which does not overwrite the global trace); a start-solid is a containment. Nothing moves |
| `ktp_door_reversal_guard` | `0` | After `pfnBlocked` returns for a blocked rotating door, if the game re-targeted the door and it still turns into the blocker, re-target it to the other destination at the game's speed (below) |

Telemetry, under `ktp_profile_frame`:

- **`push:` / `push_detail:`** — blocked pushes. `blocked` = `rotate` + `move` counts pusher moves that hit `pfnBlocked` (a frame at `ktp_pusher_step_hz 0`, a step above it, so its unit changes with the cvar); `episodes` counts runs of consecutive blocks on one pusher and is step-aware; `blocked_ms` sums the `movetime` of each blocked push and reads the same at any step rate; `client_blocks` / `victims` count player victims; `guard=` / `guard_skip=` belong to the reversal guard. Prints every interval so a zero is a measurement. A block does not leave anyone inside a door — the engine reverts both parties — so a stuck report with `blocked=0` points at the hull test, not the block path.
- **`contain:` / `contain_detail:` / `contain_episode:`** — the containment probe. `armed=` and `stops=` make a zero readable; `hits` counts arrivals at rest (one player standing in a doorway is re-counted each time), `episodes` counts runs of one pusher holding a client, and the two are not comparable. `contain_episode:` names each door by map, classname and targetname copied at the hit, because an edict index names nothing after a map change. `untracked=` non-zero means the bounded tracking table overflowed and `episodes` undercounts.

**The reversal guard writes game-DLL private data, and is pinned for that reason.** DoD's `CBaseDoor::Blocked` acts at most once per 0.25 s and, on a blocked close, reopens toward a side chosen from the last opener's facing; for about half of facings that side is past the blocker. The guard corrects the target by writing the door's angular velocity, next think and the game's private final-angle field together (the game snaps the door to that field at the end of the move). Two checks bound the write. The engine hashes the game DLL at load (one console line) and the guard runs only on the one build the field offset was read from; armed on any other it logs `door_guard: refused` and sets the cvar back to `0`. Before each write the field must equal the value implied by the door's own angles, velocity and think time, or nothing is written and `guard_skip` increments. Only `func_door_rotating` that rests closed at 0 and has no `targetname` is touched (a shared targetname means paired leaves the game moves together). A new game DLL disables the guard by design until the offset is re-read and the pinned hash updated in `sv_phys.cpp`. Under Metamod the engine hashes the `mm_gamedll` target Metamod loaded rather than Metamod itself. The reproduction and reasoning are in `design/rotating-door-holds/`.

Arming `ktp_pusher_step_hz` changes what `push:` counts; freeze a baseline before comparing.

#### Build Provenance and CI Gates

- **Version stamp refusal.** `appversion.sh` (`check_git_provenance`) fails the `appversion` CMake target before anything compiles when `HEAD` cannot be resolved, the commit count is 0 or 1, or the repository is shallow; `appversion.bat` does the same for the MSVC path. Before this a build with no readable history stamped `3.22.0.0-dev` with an empty SHA, exited 0 and printed the success banner. The case that exposed it: a Windows git worktree built through WSL, whose `.git` is a file holding a Windows path that git inside WSL reads as relative. A shallow clone is the quieter failure, because `git rev-list --count` answers 1 instead of failing. `REHLDS_ALLOW_NO_GIT=1` is the escape for a source tarball; it prints the refusal anyway and stamps `-nogit`. Build from a full clone on a native Linux filesystem, and use `fetch-depth: 0` in CI.
- **Build wrapper.** Upstream `build.sh` ends in an unconditional `exit 0`. The maintainer wrapper (`build_linux.sh`, gitignored) gates staging on artifacts newer than the run and prints `BUILD COMPLETE!` / `[KTP-BUILD] OK` or a failure banner; assert on the banner, not the exit status. Artifacts land at `build/rehlds/engine_i486.so` and `build/rehlds/dedicated/hlds_linux`.
- **KTP CI (`.github/workflows/ktp-ci.yml`).** Four jobs: header drift (the three-copy `rehlds_api.h` check and the mirrored `ktp_rewind*` headers), cross-thread console invariants, engine unit tests (cppunitlite, in a Debian 11 container because a bundled 32-bit library needs a glibc symbol removed in 2.34), and a 32-bit Linux build that uploads `engine_i486.so` and `proxy.so` as short-retention artifacts for downstream smoke tests. Upstream's own C/C++ workflow is gated off in this fork.
- **HLTV `proxy.so`** is built from the same repository but is a separate artifact on a separate deploy path: one file shared by all HLTV instances. `build_proxy.sh` builds it in a container matching the target host's distribution and refuses an artifact whose glibc symbol versions, ABI tags or `DT_NEEDED` set the target could not load (`--verify <file>` runs the checks alone). It embeds no version string, so its checksum is its only identity.

#### Extension Mode Hookchains (v3.16.0-3.22.0)

| Hook                       | Purpose                              | Used By              |
|----------------------------|--------------------------------------|----------------------|
| `SV_ClientCommand`         | Chat commands, menus                 | `register_clcmd`     |
| `SV_InactivateClients`     | Map change cleanup                   | `plugin_end`         |
| `SV_ClientUserInfoChanged` | Client info changes (re-enabled v929, `ktp_userinfo_hook`) | `client_infochanged` |
| `PF_RegUserMsg_I`          | Message ID capture                   | HUD drawing          |
| `PF_changelevel_I`         | Level change                         | `server_changelevel` |
| `PF_setmodel_I`            | Entity model assignment              | Entity model tracking |
| `AlertMessage`             | Engine log messages                  | `register_logevent`  |
| `PF_TraceLine`             | TraceLine interception               | DODX `TraceLine`     |
| `PF_SetClientKeyValue`     | Client key/value changes             | DODX stats           |
| `SV_PlayerRunPreThink`     | Player PreThink loop                 | DODX shot tracking   |
| `SV_Rcon` (v3.20.0+)       | RCON command interception            | KTPAdminAudit        |
| `Host_Changelevel_f` (v3.20.0+) | Console changelevel command     | KTPMatchHandler OT   |

#### Custom Hook: `SV_UpdatePausedHUD`

Called once per server frame while paused, from the paused branch of `SV_Frame_Internal` — at the fleet's frame rate that is about a thousand calls a second, so a consumer rate-limits its own HUD work:

```cpp
// KTP-ReHLDS sv_main.cpp
void EXT_FUNC SV_UpdatePausedHUD_Internal(void)
{
    // Terminal function: empty. Hooks do the work.
}

void SV_UpdatePausedHUD(void)
{
    // No g_psv.paused test here: the flag is temporarily cleared for the
    // rest of the frame, and the caller only gets here when not simulating.
    g_RehldsHookchains.m_SV_UpdatePausedHUD.callChain(SV_UpdatePausedHUD_Internal);
}
```

**Enables:**
- Real-time MM:SS countdown during pause
- Warning messages (30s, 10s remaining)
- Unpause countdown (5...4...3...2...1)
- Server announcements during pause

</details>

---

### KTP HLSDK (SDK Layer)

**Repository:** [github.com/afraznein/KTPhlsdk](https://github.com/afraznein/KTPhlsdk)
**Version:** see the repository `CHANGELOG.md`
**License:** Valve Half-Life 1 SDK License (non-commercial)
**Base:** Half-Life 1 SDK by Valve

<details>
<summary><b>pfnClientCvarChanged Callback</b></summary>

#### The Missing Callback

Standard Half-Life SDK does not expose client cvar query responses to game DLLs or plugins. When a server queries a client's cvar value, the response arrives at the engine but there's no standard way to notify plugins.

**The KTP HLSDK Solution:**

Added `pfnClientCvarChanged` callback to `NEW_DLL_FUNCTIONS` structure:

```cpp
// engine/eiface.h - KTP modification
typedef struct
{
    // ... existing functions ...

    // KTP Addition: client cvar-query response callback
    void (*pfnClientCvarChanged)(const edict_t *pEnt, const char *cvarName, const char *value);

} NEW_DLL_FUNCTIONS;
```

#### Data Flow

```
┌─────────────────────────────────────┐
│  Game Client                        │
│  - Server queries cvar              │
│  - Client responds with value       │
└────────────────┬────────────────────┘
                 │ Network packet
                 ↓
┌─────────────────────────────────────┐
│  KTP-ReHLDS (Modified Engine)       │
│  - Uses NEW_DLL_FUNCTIONS           │
│  - Calls pfnClientCvarChanged       │
└────────────────┬────────────────────┘
                 │ Callback
                 ↓
┌─────────────────────────────────────┐
│  KTPAMXX (Extension Mode)           │
│  - Receives callback                │
│  - Fires client_cvar_changed forward│
└────────────────┬────────────────────┘
                 │ Forward
                 ↓
┌─────────────────────────────────────┐
│  AMX Plugin (KTPCvarChecker)        │
│  - Validates cvar value             │
│  - Enforces correct value           │
└─────────────────────────────────────┘
```

#### Why This Matters

The callback fires on every cvar-query **response** the engine receives (introduced in 1.0.0; description corrected in 1.0.1). It is query-driven: nothing fires for a cvar nobody queried, so it is a response path, not continuous change detection; the consumer decides what to query.

What it adds over the stock `pfnCvarValue2`:
- A consumer sees responses to queries it did not itself issue, so one validation path covers every query source
- The response arrives with the cvar name attached, with no request-ID bookkeeping in the plugin
- No plugin-side polling loop for results; the plugin issues queries and reacts to the forward

#### Engine Implementation

```cpp
// KTP-ReHLDS sv_user.cpp
void SV_ParseCvarValue2(client_t *cl)
{
    int requestID = MSG_ReadLong();

    char cvarName[255];
    Q_strncpy(cvarName, MSG_ReadString(), sizeof(cvarName));
    cvarName[sizeof(cvarName) - 1] = 0;

    char* value = MSG_ReadString();

    if (gNewDLLFunctions.pfnCvarValue2)
        gNewDLLFunctions.pfnCvarValue2(cl->edict, requestID, cvarName, value);

    // KTP: fires for every cvar-query response
    if (gNewDLLFunctions.pfnClientCvarChanged)
        gNewDLLFunctions.pfnClientCvarChanged(cl->edict, cvarName, value);
}
```

Two wiring details worth knowing: the callback slot reaches the engine through the extension loader's `GetNewDLLFunctions` merge (the game DLL doesn't implement `pfnClientCvarChanged`, so KTPAMXX's implementation fills the empty slot), and the callback is Value2-only by design — the legacy `clc_cvarvalue` response carries no cvar name, and KTPAMXX's `query_client_cvar` always uses the Value2 form. A future caller that used the legacy query directly would bypass the callback.

#### ABI Rule and CI

`NEW_DLL_FUNCTIONS` is shared by position between the engine and every DLL built against this SDK, so it is **append-only**: a reordered, removed or mid-inserted member compiles on both sides and shifts every later function pointer at runtime. Two CI gates enforce this (`.github/workflows/ktp-ci.yml`): a structural check that the member sequence of `engine/eiface.h` at the base is a prefix of the sequence at the head (`scripts/check_abi_append_only.py`, which runs its own self-test first), and a consumer build that checks out KTPAMXX and compiles it against the SDK checkout, since a header-only repository has nothing to compile by itself.

#### Compatibility

| Component | Status | Notes |
|-----------|--------|-------|
| Standard HLDS | ❌ | Callback not called |
| ReHLDS (stock) | ❌ | Callback not called |
| KTP-ReHLDS | ✅ | Full support |
| Existing mods | ✅ | Callback is optional, backwards compatible |

</details>

---

### Layer 2: KTPAMXX (Scripting Platform)

**Repository:** [github.com/afraznein/KTPAMXX](https://github.com/afraznein/KTPAMXX)
**Version:** the core and the DODX module are versioned separately; see the fleet version table
**License:** GPL v3
**Base:** AMX Mod X 1.10.0.5468-dev

> **Version identity note:** the console banner stamps `<version>.<build-number>`, where the version comes from `product.version` and the build number is the commit count of the tree it was built from (`git rev-list --count HEAD`, via `support/generate_headers.py`). The banner therefore names a base, not a binary: the core also bakes its compile date and time, so a rebuild of the same commit is a different file. Deployments are verified by binary checksum, not by banner. Bumping `product.version` rebuilds both artifacts whether or not their source changed, so a new banner on one half does not mean that half was released.

> **Two artifacts, versioned independently:** the core (`ktpamx_i386.so`, in `addons/ktpamx/dlls/`) and the DODX module (`dodx_ktp_i386.so`, in `addons/ktpamx/modules/`) build from this one repo but ship separately, and the fleet can legitimately run a different version of each half. A version statement that says just "KTPAMXX x.y.z" is underspecified — name the artifact. (This bit in practice: three internal documents carried a single stale number for the pair, and a build cut against the wrong half nearly shipped.)

<details>
<summary><b>Extension Mode Architecture: How KTPAMXX Boots Without Metamod</b></summary>

#### Dual-Mode Operation

KTPAMXX detects its environment at load time and keeps both code paths alive:

```cpp
// Global flags set during initialization
bool g_bRunningWithMetamod;      // True if Metamod present (legacy path)
bool g_bRehldsExtensionInit;     // True if loaded as a ReHLDS extension
```

There is no special extension entry point. The engine's extension loader calls the **standard `GiveFnptrsToDll`** — the same handshake a game DLL gets — and KTPAMXX copies the real `enginefuncs_t` table straight from the engine. If no Metamod is present, it acquires the ReHLDS API and registers a small set of **bootstrap hookchains** (`SV_ActivateServer`, `PF_RegUserMsg_I` to capture user-message IDs as the game DLL registers them, `SV_ClientCommand`, `SV_InactivateClients`, `AlertMessage`, `PF_changelevel_I`, `PF_precache_model_I`).

**The API version gate (2.7.32).** Acquiring the API includes a version check (`public/resdk/mod_rehlds_api.cpp`): the engine's major must equal, and its minor be at least, the `REHLDS_API_VERSION_*` values in the vendored `public/resdk/engine/rehlds_api.h`. Hookchains are reached by a vtable index fixed at compile time, so an engine with a different table layout does not fail to load; it makes the wrong virtual call. Before 2.7.32 the vendored header declared a minor far below the table it actually described, and a rejected API skipped every hook registration without printing anything. The header now declares the engine's real minor, a rejection prints a `[KTP AMX] FATAL: ReHLDS API rejected` line, and DODX repeats the check itself before registering its own hooks. The guard only fires when the engine is behind, so an API minor bump is staged as one wave: engine, core, ReAPI and DODX together. The vendored header is a deliberate in-order prefix of the engine's, and CI (`header-drift.yml`) holds it to that.

#### Two-Stage Init

Full initialization (`KTPAMX_InitAsRehldsExtension()`) is deliberately **not** done at load time — it fires from the `SV_ActivateServer` hook, *after* `callNext()`, so ReHLDS has already merged the game DLL's user-message registrations (init before that merge would mint duplicate message IDs). It can also trigger early from the precache hook — `plugin_precache` and `force_unmodified` are only legal during the precache phase — in which case `plugin_init`/`plugin_cfg` are deferred back to server activation.

**The precache hook is gated on `ss_loading`.** `PF_precache_model_I_RH` is where `plugin_precache` fires and where every queued `force_unmodified` file is handed to the engine, once per map. `SV_InactivateClients_RH` re-arms the once-per-map latch at the start of a map change, and the hook used to treat the next `precache_model` call as the new map's precache. The game DLL can precache while clients are still being dropped, and the engine `Host_Error`s on `PF_ForceUnmodified` outside `ss_loading`, which killed servers mid-changelevel. Since the 2026-11-23 core the hook does its once-per-map work only while `IRehldsServerData::GetState() == ss_loading`; any other call goes straight to `callNext` and leaves the latch armed. Any new once-per-map work added to this hook belongs behind the same condition. `GetState()` depends on the vendored `IRehldsServerData` class in `public/resdk/engine/rehlds_interfaces.h` matching the engine slot for slot, and the header-drift gate does not cover that class.

That one function does the work the Metamod path spreads across `Meta_Attach`, `C_Spawn`, and `C_ServerActivate`: cvar registration and pointer caching (`mp_timelimit`, `hostname`), module loading from `modules.ini`, plugin loading, forward registration, per-slot player init, message-handler lookups, log rotation (`CLog::MapChange`), and finally the main config → `plugin_init` → `plugin_cfg` sequence. Understanding that consolidation is the key to the bug class described in the next section: anything stock AMXX did in a Metamod callback that this function *doesn't* re-do simply never happens.

#### Runtime Hookchain Mapping

| ReHLDS hookchain | Replaces (Metamod path) | Feeds |
|---|---|---|
| `SV_DropClient` | `pfnClientDisconnect` wrappers | `client_disconnect` / `client_disconnected` / `client_remove` |
| `ClientConnected` | `pfnClientConnect` | `client_connect` / `client_connectex` |
| `Steam_NotifyClientConnect` | auth polling | `client_authorized` (once per client) |
| `SV_Spawn_f` | `pfnClientPutInServer` | `client_putinserver` — queued into a bitmask and dispatched next frame (the player isn't network-safe inside the spawn handler); also covers map-change reconnects where `ClientConnected` doesn't fire |
| `SV_ClientUserInfoChanged` | `pfnClientUserInfoChanged` post | `client_infochanged` + name-cache refresh (engine call site exists on ReHLDS .929+). The name is copied out of the engine's rotating infokey buffer before the forward fires |
| `SV_Frame` | `pfnStartFrame` post | frame actions, **module frame callbacks**, the task manager, deferred putinserver drain |
| `SV_ClientCommand` | `pfnClientCommand` | `client_command`, registered clcmds, `menuselect`; supercede = don't `callNext` |
| `AlertMessage` | log capture | logevents + `plugin_log` (one documented difference: `callNext` runs first, so a plugin cannot suppress a log line in extension mode) |
| `SV_InactivateClients` | map-change deactivation | disconnect forwards for all players, then `plugin_end`; re-arms the once-per-map precache latch |
| `PF_precache_model_I` | `pfnSpawn` precache phase | `plugin_precache` + the `force_unmodified` queue, only while the server is `ss_loading` |
| `SV_CheckConsistencyResponse` | `pfnInconsistentFile` | `inconsistent_file` |
| `Cvar_DirectSet` | same hookchain | cvar change hooks and bound cvars (`CvarManager`) |
| `IMessageManager` per-msg-id hooks | Metamod message hooks | `register_event` parsing + module message handlers (DODX stats) |
| `pfnClientCvarChanged` (via the NEW_DLL_FUNCTIONS merge) | — (didn't exist) | `client_cvar_changed` |

#### Per-Map Lifecycle: Reload Without Reloading

Plugins are **not** reloaded per map. On map change, `KTPAMX_ReloadPlugins()` rotates the log (`CLog::MapChange`), re-reads `cmdaccess.ini`, clears the per-map subsystems (tasks, frame actions, menus, data handles, HUD sync objects, dynamic admins, cvar binds, xvars, auth state, the `CoreConfig` latches), clears and reloads the vault, lets modules drop plugin-owned state (`modules_callPluginsUnloading` — this is what clears ReAPI's per-plugin hookchain registrations), re-inits player slots, and then **re-fires `plugin_init` + `plugin_cfg` on the already-loaded AMX instances**. It finishes by re-arming the map-config timer, which is what makes `configs/maps/<map>.cfg` and `OnConfigsExecuted` run on that map. The main `amxx.cfg` is different: in extension mode it executes once per process, from the init function, not once per map as under Metamod.

Two consequences follow. First, everything `plugin_init` registers would re-register every map — so every registration subsystem dedups at registration time (multi-forwards on name+type+signature, SP-forwards on amx+function+signature, plus events, commands, and menus). Second, plugin *global variables persist across map changes* — Pawn code written for the reload-per-map world silently keeps state, which is a recurring source of "once per map" bugs in ported plugins. One deliberate omission: native-function thunk pages are never freed on reload (`plugin_natives` doesn't re-run, so freeing them would leave live AMX native tables pointing at unmapped memory — a crash class that was found the hard way).

</details>

<details>
<summary><b>Extension-Mode Lifecycle: What Metamod Used to Do For Free</b></summary>

A recurring bug class through 2026 came from one structural fact: large parts of stock AMX Mod X's init and teardown only exist on the Metamod path. `C_Spawn`, `C_ServerDeactivate_Post`, `Meta_Detach`, and the DLL-table wrappers never run in extension mode, so any state they own is never reset and any forward they fire never arrives — unless the extension-mode path re-implements it. Most of the 2.7.16-2.7.25 release arc is exactly that re-implementation, each item found the hard way (2.7.25 alone closed a review batch of them: `client_connect`/`client_authorized` double-fires per map change, `cmdaccess.ini` never loaded, `g_players_num` never decrementing on disconnect, seized slots reporting the wrong SteamID, and Metamod-mode passthroughs missing from five ReHLDS hooks):

| Fact | Consequence | Fix |
|------|-------------|-----|
| Globals persist across map changes (no plugin reload) | Any "once per map" state must be reset explicitly; several counters silently accumulated forever | Per-case resets (2.7.16-2.7.24): `CLog::MapChange()` per map (2.7.19), DODX per-map/per-slot state resets (2.7.20/2.7.24), changelevel-failure latch recovery (2.7.24) |
| `C_Spawn` never runs | The `hostname` cvar pointer was never cached — NULL for the whole process; one out-of-range `get_user_name()` call away from a game-thread crash (hit in production 2026-07-10) | 2.7.22 caches it in the extension-mode init block + NULL guards at all deref sites |
| `Meta_Detach` never runs | No module ever got detach at shutdown; module static destructors ran *after* KTPAMXX's `MF_*` surface was unmapped — a recurring shutdown segfault class | 2.7.22 exports `KTP_ExtensionShutdown`; ReHLDS .928 calls it before the dlclose loop; the detach cascade now runs on every shutdown |
| Client disconnect wrappers never run | DODX disconnect cleanup was skipped — slot reuse inherited the previous occupant's state | 2.7.24 wires cleanup through the extension-mode disconnect hook |
| `client_infochanged` ordering | The forward fired after the name cache was already refreshed, defeating the stock old-name/new-name comparison idiom | 2.7.24 fires the forward before the name assignment (paired with the ReHLDS .929 hookchain re-enable) |
| The name pointer was held across the forward | `INFOKEY_VALUE` returns a pointer into the engine's four-slot rotating buffer; a `client_infochanged` handler that made four userinfo reads overwrote it, and the cached player name became another key's value | The hook copies the name to a local string before the forwards run (core fielded 2026-08-31) |
| `C_ServerDeactivate_Post` never runs | `CoreCfg.Clear()` lived there, so the configs-executed latch stayed set after the first map: per-map configs ran once per process and `OnConfigsExecuted` stopped firing | `KTPAMX_ReloadPlugins()` clears `CoreCfg` and re-arms the config timer (core fielded 2026-11-11) |
| `register_message` / `set_msg_block` write tables only the Metamod message hooks read | A registered message hook never ran and a block blocked nothing, while both natives returned success | In extension mode both return 0, store nothing and log once per call site, naming `register_event` (core fielded 2026-11-11) |
| The precache latch re-arms at teardown, not at load | A `precache_model` during changelevel teardown ran `plugin_precache` and `force_unmodified` while the server was still active; the engine `Host_Error`ed | The hook acts only while the server state is `ss_loading` (core fielded 2026-11-23) |

The shared lesson: in extension mode, every lifecycle assumption inherited from upstream AMX Mod X has to be re-verified, because the code that honored it may simply never execute.

**Async CLog writer (2.7.19).** `log_amx` / `LogError` used to fopen/fprintf/fclose per line on the game thread — the same disk-stall class the engine fixed in ReHLDS .927, and the actual mechanism behind the fleet's 100ms+ frame-stall telemetry (log writes blocking on ext4 journal commits). 2.7.19 moves AMXX log writes onto a writer thread: a fixed 1024-slot ring where **every line carries its own resolved file path** (so daily rollover, per-map files, and the error log share one ordered queue), line-buffered stdio on the writer side, flush only when the queue drains, drop-and-count on overflow, and a synchronous fallback if the thread can't be created. Gated by the `amxx_log_async` localinfo key (default on), latched per map in `CLog::MapChange()` — which extension mode had also never run per map (it lived in the Metamod spawn callback); 2.7.19 wired it into both init and the per-map reload.

**SP forwards: dedup, recycling, and the refcount fix (2.7.22).** `registerSPForward` dedups on (amx, function, parameter signature) — necessary, because `plugin_init` re-runs every map and would otherwise mint duplicates forever. But dedup means many holders share one forward id, and pre-2.7.22 the *first* `unregisterSPForward` freed the shared slot onto a free list. The next registration of a completely different function recycled the id, and surviving holders — `set_task` timers, in-flight curl callbacks — executed the wrong function through their stale handle. The fix is a reference count: each dedup hit increments, each release decrements, only the last release frees (deferred if the forward is mid-execution), and a tripwire logs any release observed at refcount zero. This one fix retroactively explained a multi-year family of "impossible" symptoms, including an event that fired more times than it was registered.

**CTask (2.7.20/2.7.22).** The task manager kept an active-task count as a fast-path optimization (`startFrame` returns immediately at zero). A task removing *itself* from inside its own callback was decremented twice — once by the removal, once by post-execution cleanup — so the counter could hit zero with real tasks pending, silently stalling **every** `set_task` timer server-wide until something registered a new one (the cause of intermittently missing ready/confirm HUD updates). The fix makes removal skip the decrement for the currently-executing task; 2.7.22 added a re-entry guard so a nested engine frame can't double-fire a one-shot task mid-execution. A `clear()` requested while a frame is running is deferred, and since 2.7.25 the in-frame flag is a depth counter. The site that runs the deferred clear did not test that counter until the core fielded 2026-08-31, so a nested `startFrame()` freed the task vector under an outer frame still iterating it. The rule is now the same at all three re-entrant sites (tasks, forwards, message hooks): only the outermost frame performs the terminal transition. `scripts/test_reentry_guards.py` holds it in CI.

**Memory-safety mitigations at the forward boundary.** String parameters crossing into forwards are validated before `strlen`-class operations touch them: a page-probing bounded scan (`mincore` per page, length capped at a fixed probe budget) rejects unmapped or unterminated buffers and passes `""` with a log line instead of crashing — the production fix for a use-after-free class where a freed task's parameter cell was reinterpreted as a string pointer. String write-backs get a complementary writability probe and a bounds-capped copy.

**JIT.** Pawn plugins run through the classic x86 AMX JIT (`amxjitsn`): at load, bytecode is compiled and copied into an executable mapping, replacing the interpreter dispatch. The operational trap: the `debug` flag on a `plugins.ini` line loads debug info, installs the debugger hook, and **clears the JIT flag** — the plugin silently runs interpreted. Every KTP plugin carried `debug` for months before this was noticed; CI now lints `plugins.ini` for it.

</details>

<details>
<summary><b>New Forward: client_cvar_changed</b></summary>

#### Real-Time Cvar Monitoring

```pawn
/**
 * Called when a client responds to ANY cvar query.
 * Requires KTP-ReHLDS for full functionality.
 *
 * @param id        Client index (1-32)
 * @param cvar      Name of the queried cvar
 * @param value     Value returned by client (string)
 */
forward client_cvar_changed(id, const cvar[], const value[]);
```

</details>

<details>
<summary><b>Module API Extensions (v2.4.0+)</b></summary>

#### The Module API Problem

In traditional AMX Mod X with Metamod:
- Modules use Metamod's `gpGlobals` and `g_engfuncs` directly
- Metamod provides these via its DLL interface
- Modules call `GET_HOOK_TABLES()` during `Meta_Query()`

In extension mode, there's no Metamod. KTPAMXX must provide these APIs itself.

#### New Module API Functions

```cpp
// public/sdk/amxxmodule.h - exports for extension mode.
// Each MF_* name is a macro over a function pointer the module requests by name at attach.
// The pointer-returning ones return void* so the SDK header needs no engine types; cast in the module.

void* MF_GetEngineFuncs();            // enginefuncs_t*  (replaces Metamod's g_engfuncs)
void* MF_GetGlobalVars();             // globalvars_t*   (replaces Metamod's gpGlobals)
void* MF_GetGameDllFuncs();           // the game DLL's function table

int   MF_IsExtensionMode();           // non-zero when the core runs without Metamod

void* MF_GetRehldsApi();              // IRehldsApi*
void* MF_GetRehldsHookchains();       // IRehldsHookchains*
void* MF_GetRehldsFuncs();            // const RehldsFuncs_t*
void* MF_GetRehldsServerData();       // IRehldsServerData*
void* MF_GetRehldsMessageManager();   // IMessageManager*

// User-message ID by name, from the IDs captured as the game DLL registered them
int   MF_GetUserMsgId(const char* name);

// Per-message handlers. handler runs once per message parameter (end_handler = false)
// or once after the last parameter (end_handler = true).
bool  MF_RegModuleMsgHandler(int msg_id, void (*handler)(void* mValue), bool end_handler);
bool  MF_UnregModuleMsgHandler(int msg_id, void (*handler)(void* mValue), bool end_handler);
// Runs once at the start of a message, before the per-parameter handlers
bool  MF_RegModuleMsgBeginHandler(int msg_id,
          void (*handler)(int msg_id, int dest, int player_index, edict_t* ed));

// Per-frame callback (replaces Metamod's StartFrame hook)
void  MF_RegModuleFrameFunc(void (*callback)(void));
void  MF_UnregModuleFrameFunc(void (*callback)(void));
```

#### How Modules Use It

```cpp
// In the module's attach path (this is the shape DODX uses)
void OnAmxxAttach() {
    // The pointers are null when the core predates the export, so test before calling
    if (MF_GetEngineFuncs) {
        enginefuncs_t* pEngfuncs = (enginefuncs_t*)MF_GetEngineFuncs();
        if (pEngfuncs)
            memcpy(&g_engfuncs, pEngfuncs, sizeof(enginefuncs_t));
    }
    if (MF_GetGlobalVars)
        gpGlobals = (globalvars_t*)MF_GetGlobalVars();

    if (MF_GetRehldsHookchains)
        g_pRehldsHookchains = (IRehldsHookchains*)MF_GetRehldsHookchains();
}
```

A module that dereferences hookchain slots should check the ReHLDS API version itself (`MF_GetRehldsApi()`, then `GetMajorVersion()`/`GetMinorVersion()`, which are the first two slots and have never moved) and refuse to register on a mismatch. DODX does this since 2.7.32.

#### The Plumbing Behind It

- **Module loading:** KTPAMXX dlopens each line of `configs/modules.ini` itself (during extension init), queries `AMXX_Query`, then calls `AMXX_Attach(Module_ReqFnptr)` — modules pull every core function they need *by name* through that request function against a registration table. This is why the engine never sees dodx/reapi/amxxcurl as libraries it loaded, and why their teardown had to be routed through KTPAMXX (`KTP_ExtensionShutdown` → per-module `AMXX_Detach` → dlclose, all while the core is still mapped).
- **Frame callbacks:** `MF_RegModuleFrameFunc` appends to a callback list that KTPAMXX pumps from its `SV_Frame` hookchain handler — once per engine frame, after `callNext()`, and skipped while a map change is in progress. This single mechanism is what lets KTPAmxxCurl poll its asio event loop every server frame without Metamod's `pfnStartFrame`. The same handler runs the task manager and the map-config timer, but only every 0.1 s of game time.
- **Message handlers:** `MF_RegModuleMsgHandler` stores per-message-id handler chains, and the core installs one ReHLDS `IMessageManager` hook per hooked message id. Module handlers (begin/param/end) run around the core's own event parsing — this is how DODX observes `CurWeapon`, `DeathMsg`, and `ObjScore` without engine-level message interception.
- **What the message hook does not serve:** plugin-side `register_message` and `set_msg_block`. Those natives write `msgHooks[]`/`msgBlocks[]`, which only the Metamod `C_MessageBegin`/`C_MessageEnd` path reads. In extension mode they return 0 and log `... was refused: register_message is not dispatched in extension mode; use register_event` once per call site per plugin load (`amxmodx/messages.cpp`). A plugin that must see a message uses `register_event`; a module uses `MF_RegModuleMsgHandler`. `scripts/test_message_hooks_ext_mode.py` fails CI if the dispatcher ever starts reading `msgHooks`, which is the point at which the refusals would have to be removed.
- **Gameconfig resolution:** `CGameConfigs.cpp` resolves the "server" library for signature lookups. In the normal extension shape it finds the game DLL through the engine-facing entity interface. When a `mm_gamedll` localinfo declares a game DLL (the split-loader shape used by the bot-driven CI lane, where Metamod hosts the bots and loads the game DLL), it opens that file with `RTLD_LAZY | RTLD_NOLOAD` and verifies the `GiveFnptrsToDll` anchor belongs to it. A declared DLL that is not mapped at all is treated as a stale localinfo and falls through to the normal path; one that is mapped but fails the identity check fails closed.

#### Module Compatibility Matrix

| Module | Extension Mode | Notes |
|--------|---------------|-------|
| **KTP-ReAPI** | ✅ Full | Uses `MF_GetEngineFuncs()`, registers ReHLDS hooks |
| **KTP AMXX Curl** | ✅ Full | Uses `MF_RegModuleFrameFunc()` for async |
| **DODX** | ✅ Full | Uses `MF_GetEngineFuncs()` + PreThink hookchain |
| **DODFun** | N/A | Not loaded — natives ported to DODX |
| **SQLite** | ❌ Broken | Has Metamod-specific code paths |
| **MySQL** | ⚠️ Untested | May work, not verified |

</details>

<details>
<summary><b>KTP-Specific Natives (v2.6.0)</b></summary>

#### ktp_drop_client Native

Drops a client via ReHLDS API, bypassing blocked kick command:

```pawn
/**
 * Drop a client from the server via ReHLDS DropClient API.
 * Works even when kick console command is blocked at engine level.
 *
 * @param id        Client index (1-maxClients)
 * @param reason    Disconnect reason shown to client (optional)
 * @return          1 on success, 0 on failure
 * @error           ReHLDS API unavailable, index out of range, or player not in game
 */
native ktp_drop_client(id, const reason[] = "");
```

The native is registered by the core (`amxmodx/amxmodx.cpp`) but is not declared in any include shipped with KTPAMXX. A plugin that uses it declares the `native` line itself, as KTPAdminAudit does.

**Implementation in KTPAMXX** (abridged from `amxmodx/amxmodx.cpp`):
```cpp
static cell AMX_NATIVE_CALL ktp_drop_client(AMX *amx, cell *params)
{
    if (!RehldsFuncs || !RehldsSvs) {
        LogError(amx, AMX_ERR_NATIVE, "ReHLDS API not available - ktp_drop_client requires ReHLDS");
        return 0;
    }

    int index = params[1];
    if (index < 1 || index > gpGlobals->maxClients) {
        LogError(amx, AMX_ERR_NATIVE, "Invalid player index %d", index);
        return 0;
    }

    CPlayer* pPlayer = GET_PLAYER_POINTER_I(index);
    if (!pPlayer->ingame) {
        LogError(amx, AMX_ERR_NATIVE, "Player %d is not in game", index);
        return 0;
    }

    // The reason is read only if the caller actually pushed a second argument
    int len;
    const char* reason = "";
    if (params[0] / sizeof(cell) >= 2)
        reason = get_amxstring(amx, params[2], 0, len);

    // ReHLDS client indices are 0-based
    IGameClient* client = RehldsSvs->GetClient(index - 1);
    if (!client)
        return 0;   // (also raises a native error)

    // false = not a crash; an empty reason is sent as "Kicked by admin"
    if (reason[0] != '\0')
        RehldsFuncs->DropClient(client, false, "%s", reason);
    else
        RehldsFuncs->DropClient(client, false, "Kicked by admin");
    return 1;
}
```

Every failure path raises a native error, so a caller that passes a disconnected slot gets an AMXX error line and an aborted callback, not just a 0. Check `is_user_connected()` first.

**Why This Native Exists:**

KTP-ReHLDS blocks `kick`, `banid`, and related commands to prevent untraceable RCON kicks.
This native provides an audited alternative that:
1. Can only be called from plugins (not RCON)
2. Plugins can log who initiated the kick
3. Works with KTPAdminAudit for full accountability

</details>

<details>
<summary><b>ktp_discord.inc - Shared Discord Integration</b></summary>

#### Purpose

Multiple KTP plugins post to Discord through the relay:
- KTPMatchHandler (match notifications)
- KTPAdminAudit (kick/ban logging)
- KTPCvarChecker (violation alerts)
- KTPFileChecker (file inconsistencies)
- KTPHLTVRecorder

Instead of each plugin carrying its own config loader and HTTP code, `plugins/include/ktp_discord.inc` provides both. It is a stock-only include: every plugin that includes it compiles its own copy of the state and functions, so each plugin loads `discord.ini` itself. It requires the curl module (it includes `<curl>` and `<amxmisc>`).

#### Include File

Signatures as they are in the include (bodies omitted):

```pawn
// Channel types, passed where a function takes channelType
#define KTP_DISCORD_CHANNEL_DEFAULT     0   // discord_channel_id
#define KTP_DISCORD_CHANNEL_AUDIT       1   // first audit channel
#define KTP_DISCORD_CHANNEL_12MAN       2   // falls back to the default channel
#define KTP_DISCORD_CHANNEL_SCRIM       3   // falls back to the default channel
#define KTP_DISCORD_CHANNEL_ADMIN       4
#define KTP_DISCORD_CHANNEL_DRAFT       5   // no fallback: requires its own key

#define KTP_DISCORD_MAX_AUDIT_CHANNELS  10

// Embed colors (decimal RGB)
#define KTP_DISCORD_COLOR_RED       16711680    // 0xFF0000
#define KTP_DISCORD_COLOR_ORANGE    16750848    // 0xFFA500
#define KTP_DISCORD_COLOR_GREEN     65280       // 0x00FF00
#define KTP_DISCORD_COLOR_BLUE      3447003     // 0x3498DB
#define KTP_DISCORD_COLOR_PURPLE    10181046    // 0x9B59B6

// Load <configsdir>/discord.ini. Call from plugin_cfg().
// Returns true when a relay URL, an auth secret and at least one channel were found.
stock bool:ktp_discord_load_config();

stock bool:ktp_discord_is_enabled();

// Resolve a channel type to a channel ID
stock bool:ktp_discord_get_channel(channelType, output[], maxlen);

// Plain-text messages
stock bool:ktp_discord_send(const message[]);                    // default channel
stock bool:ktp_discord_send_to(channelType, const message[]);
stock ktp_discord_send_audit(const message[]);                   // every audit channel; returns the count sent

// Embeds
stock bool:ktp_discord_send_embed(const title[], const description[], color = KTP_DISCORD_COLOR_BLUE);
stock bool:ktp_discord_send_embed_to(channelType, const title[], const description[], color = KTP_DISCORD_COLOR_BLUE);
stock ktp_discord_send_embed_audit(const title[], const description[], color = KTP_DISCORD_COLOR_BLUE);  // returns the count sent

// Lower level
stock ktp_discord_escape_json(const input[], output[], maxlen);
stock ktp_discord_send_raw(const payload[]);                     // POST a finished JSON payload to the relay URL
stock ktp_discord_send_raw_to(const endpoint[], const payload[]);
stock ktp_discord_get_relay_url(output[], maxlen);
stock ktp_discord_get_audit_channel_count();
stock bool:ktp_discord_get_audit_channel(index, output[], maxlen);
```

Messages and embed text are JSON-escaped by the include. Valid UTF-8 passes through; malformed high bytes are dropped so one bad player name cannot invalidate a payload. The embed description goes through a 2,200-cell global buffer and the whole payload through a 3,072-cell one, which bounds how much text one embed can carry.

#### Configuration File (`discord.ini`)

```ini
; Path: <configsdir>/discord.ini
; Lines starting with ; # or // are comments. Keys are matched case-insensitively.

; Required: the full relay endpoint (POSTed to verbatim; the prewarm assumes the /reply suffix)
discord_relay_url=https://your-relay.example.com/reply
discord_auth_secret=your-shared-secret-here

; Default channel
discord_channel_id=1234567890123456789

; Optional match-type channels
discord_channel_id_12man=3333333333333333333
discord_channel_id_scrim=2222222222222222222
discord_channel_id_draft=4444444444444444444

; Audit channels: every key containing "discord_channel_id_audit" is collected
; (up to 10, duplicates dropped), and the admin channel is added to the same list
discord_channel_id_audit=5555555555555555555
discord_channel_id_audit_competitive=6666666666666666666
discord_channel_id_admin=7777777777777777777
```

The include is enabled when it has the URL, the secret, and either a default channel or at least one audit channel. A plugin may read further keys from the same file with its own parser; those are documented with the plugin.

#### Usage Example

```pawn
#include <amxmodx>
#include <ktp_discord>

public plugin_cfg() {
    ktp_discord_load_config();
}

public OnPlayerViolation(id, const cvar[], const value[]) {
    if (!ktp_discord_is_enabled())
        return;

    new name[32];
    get_user_name(id, name, charsmax(name));

    new description[256];
    formatex(description, charsmax(description),
        "**Player:** %s^n**Cvar:** %s^n**Value:** %s",
        name, cvar, value);

    ktp_discord_send_embed_audit("Cvar Violation", description, KTP_DISCORD_COLOR_RED);
}
```

#### HTTP Request Format

Each send is an asynchronous POST through the curl module to `discord_relay_url`. The secret travels in a request header, not in the body:

```
Content-Type: application/json
X-Relay-Auth: <discord_auth_secret>
```

```json
{
    "channelId": "1234567890123456789",
    "embeds": [{
        "title": "Cvar Violation",
        "description": "**Player:** SomePlayer\n**Cvar:** r_fullbright\n**Value:** 1",
        "color": 16711680,
        "footer": { "text": "<hostname> - <map>" }
    }]
}
```

A plain-text send has the same shape with `"content"` in place of `"embeds"`. Requests carry a 5 s total and 2 s connect timeout, TCP keepalive, and a five-minute DNS cache; the completion callback logs any curl error and cleans up the handle.

#### Lifecycle Details That Matter in Extension Mode

`plugin_cfg` re-fires on every map change, so `ktp_discord_load_config()` runs once per map, not once per process. Two parts of the include are written around that:

- **The header list is rebuilt per map and the old one is never freed.** A request posted just before a changelevel can still be in flight holding the old list; freeing it handed libcurl a dangling pointer (include v1.3.6). The leak is two small headers per map change and ends at the nightly restart.
- **The TLS prewarm runs once per process.** `ktp_discord_prewarm()` fires a GET at the relay's `/health` path so the DNS, TCP and TLS setup does not land on the first admin action. It is latched in a global, which in extension mode survives map changes. Before the latch (2026-08-07) every plugin prewarmed on every map, and on hosts where the map-load stall outran the request timeout each one logged a curl timeout. Do not raise the timeout to quiet such errors; the fix was removing the redundant work.

</details>

<details>
<summary><b>Building, the Plugin Compiler, and Artifact Identity</b></summary>

#### Building

`build_linux.sh` builds the C++ side with AMBuild (`configure.py --enable-optimize --no-mysql --no-plugins`) and, unless `KTP_NO_STAGE=1` is set, copies the results into the local test tree. Four things about it are not obvious:

- **Judge the build by its banners, not its exit code.** Callers pipe the script, so the shell reports the pipe's status. The script prints `[KTP-BUILD] FAILED: ...` from an EXIT guard on any non-zero exit and ends a good run with `[KTP-BUILD] OK: KTPAMXX build_linux.sh`.
- **The banners cover the C++ side only.** `--no-plugins` means no in-tree plugin is compiled, and `BUILD SUCCESS!` prints regardless. In-tree plugins are built by `plugins/compile.sh`, which has its own banner pair, deletes the previous `.amxx` before each compile (a failed `amxxpc` otherwise leaves the old one in place), and gates each plugin on a non-empty artifact.
- **Build from a real clone, never a git worktree.** `support/Versioning` opens `<source>/.git/HEAD` as a path, and a worktree's `.git` is a file. `public/amtl` is a submodule, so clone with `--recursive`.
- **The HLSDK must be a sibling directory** named `hlsdk` or `KTPhlsdk`; a default clone of the SDK repo lands under a name the script does not accept on a case-sensitive filesystem.

#### What Is Reproducible and What Is Not

| Artifact | Rebuilds to the same bytes? | Why |
|---|---|---|
| Core and module `.so` | No | The compile date is baked in (the core also bakes the time), and the absolute build path lands in the debug sections. DODX reproduces only from the same path on the same day; the core not at all |
| In-tree plugins (`stats_logging`, `admin`) | Yes, from the same commit and the same include layout | `plugins/compile.sh` generates no `build_info.inc`, so no timestamp is baked |
| Standalone plugin repos | No | Their own `compile.sh` writes a per-minute `KTP_BUILD_TIME` into a generated `build_info.inc`, which `ktp_version_reporter.inc` picks up |

Two details sit behind the "yes" row:

- **The include layout is part of the input.** The debug block records each include by the path the compiler opened it under. Compiling in `plugins/dod` with `-i../include` and compiling the same sources flat beside an `include/` directory give identical code and data segments and different trailing debug bytes. Moving the whole tree to another absolute path changes nothing. A rebuild that does not match a recorded base is therefore not evidence against the base until both layouts have been tried. To compare two builds, inflate both payloads: equal bytes up to the AMX header's `size` field means the same code.
- **`amxxpc` zero-initialises the plugin image (2026-10-09).** `ReadFileIntoPl()` allocates `AMX_HEADER.size + AMX_DBG_HDR.size` bytes and reads the `.amx` into it. The debug header overstates what the compiler wrote, so the read is short, and before the fix the unread tail shipped as raw heap: small plugins built to a different checksum on every run. The buffer is now `new char[size]()`. The `()` is the whole fix and `scripts/test_amxxpc_image_zeroinit.py` holds it in CI. The oversizing in `append_dbginfo()` was left as it is, because correcting it would change every artifact's bytes.

Nothing pins the `amxxpc` binary itself; it is a build output. An artifact whose checksum has been reviewed is never rebuilt to "re-verify" it.

To find a string inside a `.amxx`, inflate the payload first and then search for the text as little-endian 32-bit cells (AMX stores unpacked strings one cell per character). `strings` on the raw file returns a false zero.

#### `ktp_version_reporter.inc`

Each KTP plugin includes `ktp_version_reporter` and calls `KTP_RegisterVersion(PLUGIN_NAME, PLUGIN_VERSION)` from `plugin_init()`. The first plugin to register creates the `amx_ktp_versions` console command and a `KTP_OnVersionDump` multi-forward; when the command runs, each plugin prints its own line (name, version, and the build SHA and time from `build_info.inc`, or `unknown` when that file is absent). There is no shared storage: an earlier design accumulated every entry in one localinfo value and silently lost entries past the engine's per-value length cap. The fleet's deploy verification reads this command, so a plugin that never registers is invisible to the runtime half of that check even when its file checksum is verified.

#### CI Gates Specific to This Repo

- **`version-consistency`** (`support/check_versions.py`): `product.version`, the README literals and the CHANGELOG must agree.
- **`header-drift.yml`**: the vendored `rehlds_api.h` must carry the engine's version macros and be an in-order prefix of the engine's `IRehldsHookchains`, `RehldsFuncs_t` and `IRehldsApi`, checked with the prefix checker KTP-ReHLDS ships. It does not cover `rehlds_interfaces.h`.
- **Source-contract tests in `ci.yml`** (`scripts/test_*.py`, each run with `--selftest` first so a check that cannot fail is caught): the re-entry depth guards, native parameter-count contracts, the extension-mode `register_message` refusals, and the `amxxpc` zero-init, alongside the DODX and stats tests.
- **Hooks**: `.githooks/pre-commit` refuses a bare `git commit` or `commit -a` in the shared main checkout when anything is staged (enable with `git config core.hooksPath .githooks`); the pre-push gate sweeps tracked shell scripts for CRLF and syntax errors before the Docker builds.

</details>

<details>
<summary><b>Path and Naming Changes</b></summary>

#### KTP Branding

| Component         | Standard AMX Mod X         | KTPAMXX                           |
|-------------------|----------------------------|-----------------------------------|
| Main binary       | `amxmodx_mm.dll/.so`       | `ktpamx.dll` / `ktpamx_i386.so`   |
| Module suffix     | `*_amxx.dll/.so`           | `*_ktp.dll` / `*_ktp_i386.so`     |
| Configs directory | `addons/amxmodx/`          | `addons/ktpamx/`                  |
| Plugins directory | `addons/amxmodx/plugins/`  | `addons/ktpamx/plugins/`          |

#### Directory Structure

```
addons/ktpamx/
├── dlls/
│   └── ktpamx.dll (or ktpamx_i386.so)
├── configs/
│   ├── amxx.cfg
│   ├── plugins.ini
│   ├── modules.ini
│   ├── users.ini
│   ├── ktp_maps.ini
│   ├── discord.ini
│   └── ktp_file.ini
├── data/
├── logs/
├── modules/
│   ├── reapi_ktp.dll / reapi_ktp_i386.so
│   ├── amxxcurl_ktp.dll / amxxcurl_ktp_i386.so
│   └── dodx_ktp.dll / dodx_ktp_i386.so
├── plugins/
│   ├── KTPMatchHandler.amxx
│   ├── ktp_cvar.amxx
│   ├── ktp_file.amxx
│   ├── KTPAdminAudit.amxx
│   └── stats_logging.amxx
└── scripting/
```

</details>

---

### Layer 3: KTP-ReAPI (Engine Bridge Module)

**Repository:** [github.com/afraznein/KTP-ReAPI](https://github.com/afraznein/KTP-ReAPI)
**Version:** see the fleet version table (and the note below on why the self-reported string is not an identity)
**License:** GPL v3
**Base:** ReAPI 5.26+

> **The version a ReAPI module reports is a hardcoded literal, not something the build derives.** `Plugin_info.version` in `reapi/src/meta_api.cpp` — the string `amxx modules` prints — is typed by hand at each release. It sat at `5.25.0.0-ktp` for seven releases before 5.29.0.367 corrected it, and it can go stale again the same way; two different builds can also report the same string. The generated `APP_VERSION` cannot stand in for it, because `appversion.h` is produced from the commit count and reads `-dev`, never the release tag. Identify a deployed ReAPI build by checksum against the release record, never by the reported string.

**v5.29.0.365 (2026-07):** every native now runs behind a real parameter-bounds sentinel (`Natives_Checks`), and `RegisterHookChain` returns a checkable result with plugin attribution instead of failing silently — a plugin can now detect that a hook didn't register rather than discovering it by absence of callbacks.

**v5.29.0.367 / .368 (2026-08):** `.367` made the extension-mode unload path delete per-entity callbacks (see the map-change contract below). `.368` raised the module's ReHLDS API minor version to match the engine's, which turned a silent layout mismatch into a refusal to load (see "The ReHLDS API version gate" below).

ReAPI's job in this stack is translation: it turns ReHLDS's C++ hookchains into AMX forwards that Pawn plugins can register with `RegisterHookChain`, and exposes engine control functions (pause, client drop, cvar access) as natives. It is the only module that gives plugins frame-accurate engine hooks.

<details>
<summary><b>Extension Mode Operation</b></summary>

#### No Metamod Required

KTP-ReAPI operates in extension mode via `REAPI_NO_METAMOD` compile flag:

```cpp
// reapi/src/extension_mode.h
#define REAPI_NO_METAMOD

// Stubs for Metamod macros
#define SET_META_RESULT(x)
#define RETURN_META(x) return
#define RETURN_META_VALUE(x, val) return val
```

Upstream ReAPI's code is written against Metamod's macro vocabulary, so extension mode stubs those macros to no-ops rather than rewriting every call site — the same source compiles for both worlds.

#### Engine Access via KTPAMXX

```cpp
// reapi/src/main.cpp (condensed)
// KTP-ReAPI gets engine functions from KTPAMXX, not Metamod
void OnAmxxAttach() {
    if (g_amxxapi.GetEngineFuncs && g_amxxapi.GetGlobalVars) {
        enginefuncs_t* pEngFuncs = g_amxxapi.GetEngineFuncs();
        if (pEngFuncs)
            memcpy(&g_engfuncs, pEngFuncs, sizeof(enginefuncs_t));
        gpGlobals = g_amxxapi.GetGlobalVars();
    }

    api_cfg.Init();
    g_pEdicts = g_engfuncs.pfnPEntityOfEntIndex(0);

    // Registers ReAPI's own ReHLDS hooks; requires ReHLDS
    ExtensionMode_Init();
}
```

The engine function table is copied, not pointed at, and this has to happen before anything touches `g_engfuncs` or `gpGlobals`. `ExtensionMode_Init()` (`reapi/src/extension_mode.cpp`) then points `g_pengfuncsTable` at that copy, takes the game DLL function table from `g_RehldsFuncs->GetEntityInterface()`, and registers the two engine hooks the module needs for its own bookkeeping: `SV_ActivateServer` and `ED_Free` (the latter prunes per-entity callbacks when an entity is freed).

#### How a hookchain becomes a Pawn forward

When a plugin calls `RegisterHookChain(RH_SV_UpdatePausedHUD, "OnPausedHUDUpdate")`:

1. ReAPI registers (once per chain) its own C++ handler on the corresponding ReHLDS hookchain.
2. The plugin's public function is registered as an AMX single-plugin forward through the module API's `RegisterSPForwardByName` (`g_amxxapi.RegisterSPForwardByName`), and the resulting forward id is appended to that chain's handler list with its priority.
3. When the engine fires the chain, ReAPI's handler marshals the C++ parameters into AMX cells, executes each registered forward in priority order, and maps the Pawn return (`HC_CONTINUE` / `HC_SUPERCEDE` / ...) back onto the hookchain protocol — `HC_SUPERCEDE` skips the original engine function, exactly like a Metamod supercede.

Since 5.29.0.365 the registration returns a checkable hook handle (`INVALID_HOOKCHAIN`, 0, on failure) and logs the owning plugin's name, so a typo'd chain id or a missing public function is a startup log line instead of a hook that silently never fires. (Pre-.365, a failure raised a native error that aborted the caller's entire `plugin_init` — one bad registration could take out a plugin's whole startup.) A failed registration does not abort the calling public, so a plugin that depends on the hook has to check the handle.

**The extension-mode contract every plugin must follow:** hookchain registrations are cleared on every map change. KTPAMXX's per-map reload calls the modules' plugins-unloading hook, and ReAPI's `AMXX_PluginsUnloading()` clears the hookchain, message-hook and query-file managers there. Re-register in `plugin_init` — which re-runs each map — and never cache hook handles across maps.

Since 5.29.0.367 the same function also deletes every per-entity callback (`SetThink`/`SetTouch` and relatives). Under Metamod that happened in `ServerDeactivate_Post`, which never runs in extension mode, and the `ED_Free` hook does not cover it either: map teardown releases entity private data without going through `ED_Free`. Without the explicit delete, an entry survived the map holding a raw entity pointer, and dispatch matches on pointer equality, so a next-map entity recycled onto the same address could run the previous map's callback. Two other things the Metamod teardown does (nulling `g_pEdicts` and the game-rules pointer) are deliberately not ported: the unload hook runs after the new map's `SV_ActivateServer` has republished both, so nulling them there would wipe live pointers.

#### The ReHLDS API version gate

KTP-ReHLDS's `IRehldsHookchains` is not upstream's: `SV_UpdatePausedHUD` is inserted mid-table and further KTP chains are appended. Consumers call hookchain accessors by vtable slot fixed at compile time, so a module built against the KTP layout and loaded on an engine with a different one does not fail to resolve anything; it calls the wrong virtual. The only guard is the version handshake, and it is one-directional: it rejects an engine *older* than the module expects.

Since 5.29.0.368 the module's `REHLDS_API_VERSION_MINOR` mirrors the engine's (16), where it had been left at upstream's 15 while the layout had already diverged. KTPAMXX's core and DODX made the same change in the same release wave, and DODX gained its own check rather than relying on the core's. Two consequences for a maintainer:

- **A change to the engine's hookchain layout must bump the minor version in every consumer's copy of `rehlds_api.h`**, and engine, core, ReAPI and DODX then have to activate at the same restart.
- **Modules ahead of the engine refuse to load; an engine ahead of the modules still loads silently.** When the pieces cannot swap atomically, the safe order is modules first.

#### Engine control natives

`rh_set_server_pause(bool)` — the pause primitive KTPMatchHandler is built on — calls straight through to the ReHLDS API's `SetServerPause()`, which flips the engine's paused state and broadcasts the pause state to clients (respecting `ktp_silent_pause`). This works with `pausable 0`, which is exactly the point: players cannot pause, plugins can.

</details>

<details>
<summary><b>Custom KTP Hooks: RH_SV_UpdatePausedHUD & RH_SV_Rcon</b></summary>

The fork exposes four KTP-ReHLDS chains that stock ReAPI does not have, all declared in `reapi_engine_const.inc`: `RH_SV_UpdatePausedHUD`, `RH_SV_Rcon`, and the two map-change chains `RH_PF_changelevel_I` (game-DLL `pfnChangeLevel` calls, params `(const map[], const landmark[])`) and `RH_Host_Changelevel_f` (the console `changelevel` command, params `(const map[], const startspot[])`).

#### Pause HUD Hook (RH_SV_UpdatePausedHUD)

```pawn
// In reapi_engine_const.inc
enum RehldsHook {
    // ... standard hooks ...

    /*
    * Description:  Called during pause to allow HUD updates (KTP-ReHLDS custom hook)
    * Params:       ()
    * @note         This is a KTP-ReHLDS specific hook, not available in standard ReHLDS
    */
    RH_SV_UpdatePausedHUD,
};
```

#### RCON Audit Hook (RH_SV_Rcon) - v3.20.0+

```pawn
// In reapi_engine_const.inc
enum RehldsHook {
    // ... standard hooks ...

    /*
    * Description:  Called when an RCON command is received (KTP-ReHLDS custom hook)
    * Params:       (const command[], const from_ip[], bool:is_valid)
    * @param command    The RCON command string (after password parsing)
    * @param from_ip    The source IP address as a string
    * @param is_valid   True if RCON password was valid, false otherwise
    * @note             This is a KTP-ReHLDS specific hook for RCON audit logging
    */
    RH_SV_Rcon,
};
```

The handler receives the command text, the sender's address as a string and whether the password was valid, so one hook covers both accepted commands and failed attempts.

**Used By:** KTPAdminAudit v2.2.0+ for logging RCON quit/restart commands to Discord

#### Plugin Usage

```pawn
#include <amxmodx>
#include <reapi>

public plugin_init() {
    #if defined RH_SV_UpdatePausedHUD
        RegisterHookChain(RH_SV_UpdatePausedHUD, "OnPausedHUDUpdate", .post = false);
    #endif
}

#if defined RH_SV_UpdatePausedHUD
public OnPausedHUDUpdate() {
    if (!g_bIsPaused) return HC_CONTINUE;

    // Calculate time remaining
    new iElapsed = get_systime() - g_iPauseStartTime;
    new iRemaining = g_iPauseDuration - iElapsed;
    new iMinutes = iRemaining / 60;
    new iSeconds = iRemaining % 60;

    // Update HUD for all players
    set_hudmessage(255, 255, 0, -1.0, 0.35, 0, 0.0, 0.1, 0.0, 0.0, -1);
    show_hudmessage(0, "== PAUSED ==^n%02d:%02d remaining", iMinutes, iSeconds);

    return HC_CONTINUE;
}
#endif
```

</details>

---

### Layer 4: KTP AMXX Curl (HTTP Module)

**Repository:** [github.com/afraznein/KTPAMXXCurl](https://github.com/afraznein/KTPAMXXCurl)
**Version:** see the fleet version table
**License:** MIT
**Base:** AmxxCurl by Polarhigh

Every HTTP call on a KTP server (Discord embeds, HLTV control, backend integrations) goes through this module, so its failure modes reach everything. Most of its 2026 history is hardening:

**Key safety features (v1.3.x):**
- **`curl_get_response_body` native** (v1.3.0) - Retrieve HTTP response body from completed requests
- **Persistent header slist** (v1.3.0) - Shared `curl_slist` created once at init, preventing use-after-free with overlapping async requests
- **In-flight callback safety** (v1.3.4) - `IsAmxValid()` checks before calling into Pawn, deferred cleanup for in-flight handles
- **POSTFIELDS copy safety** (v1.3.5) - Auto-upgrades `CURLOPT_POSTFIELDS` to `CURLOPT_COPYPOSTFIELDS` for async requests
- **Detach cleanup** (v1.3.6) - `curl_global_cleanup` leak fix, wall-clock timeout for `OnAmxxDetach`, `CurlReset` re-binding fix

**The shutdown-teardown arc (v1.3.9-1.3.13, May-July 2026).** A recurring shutdown segfault traced to static destructors running after KTPAMXX's function surface was unmapped — because extension-mode shutdown never called module detach at all (`Meta_Detach` is Metamod-only). 1.3.9/1.3.10 added an atomic detached flag so late destructors take a safe path; 1.3.12 armed it via `atexit` so it works even when detach never runs; 1.3.13 made that handler do the real teardown (detach in-flight handles from the multi while libcurl and asio are still alive). The structural fix — ReHLDS .928's `KTP_ExtensionShutdown` callback plus the KTPAMXX 2.7.22 export — means detach now genuinely runs at shutdown; the module-side guards stay as defense in depth.

**Socket lifecycle fix (v1.3.14, 2026-07).** The module was closing sockets libcurl still owned on `CURL_POLL_REMOVE`, which destroyed libcurl's keep-alive connection cache — every HTTP call re-dialed a fresh TCP connection, and under the right timing produced the crash class 1.3.11 had to defuse at the callback boundary. `CURL_POLL_REMOVE` means "stop polling this fd", not "this fd is dead"; real fd death is signaled only via `CURLOPT_CLOSESOCKETFUNCTION`. Curl-owned sockets now stay open in the map with their pending waits cancelled, and the close callback is the single place an fd is ever closed. Connection reuse works for the first time, guarded by an integration test that fails on the old build.

**Crash-safety hardening (v1.3.15, 2026-07).** Wrapped the outermost game-thread boundary (`AsioPoller::Poll`) in exception guards — the engine is built without exception support, so anything escaping an asio handler previously terminated the server. Also: unsupported callback options now log and return an error instead of throwing across the native boundary, `curl_global_cleanup` ordering fixed relative to multi-handle teardown, and a failed `curl_multi_add_handle` no longer leaves a permanent zombie handle.

**`curl_easy_getinfo` and handle reuse (v1.3.16, 2026-08).** A `CURLINFO_STRING` read passed libcurl's `char*` straight to the AMX string writer with no NULL check. libcurl returns success with a null pointer for an absent header, so a response without a `Content-Type` was enough for a remote server to segfault the game thread. The long, double and slist branches had the same uninitialized local and wrote it back to Pawn without checking the result code. All four are now initialized and write back only on `CURLE_OK`; on failure the plugin's cell is left as passed in. The same cut fixed `curl_get_response_body` on a reused easy handle, which returned the previous transfer's body with the new one appended: the body is now cleared in `Perform()`, not at completion, because it has to survive until the plugin reads it.

**Per-direction wait arming (v1.3.17, 2026-08).** `SocketData::previous_action` was doing two jobs: recording what libcurl last asked for and standing in for which asio waits were pending. On `CURL_POLL_INOUT` both a read and a write wait were armed; when the write fired first libcurl could drop the socket to `CURL_POLL_IN`, and the completion guard then matched neither case for the still-pending read. The readiness event was discarded and the transfer hung until `CURLOPT_TIMEOUT`. Arming is now tracked per direction (`read_armed` / `write_armed`), `ArmWaits()` skips a direction that is already pending, each handler reports only the direction it was armed for, and a completed wait is always reported to libcurl. The fix came with a standalone harness (`tests/build_harness.sh`, `tests/test_curl_multi_rearm.cc`) that fails on the old code and passes on the new, and runs in CI.

<details>
<summary><b>The Non-Blocking Model: One Poll Per Frame</b></summary>

The module's design constraint is absolute: the game thread runs well over a thousand frames a second, so **no curl operation may ever block it** — not DNS, not connect, not TLS, not a slow response. The architecture that satisfies this:

```
Pawn plugin                      game thread, per frame                 network
───────────                      ──────────────────────                ───────
curl_easy_perform(handle,        CurlFrameCallback()                   sockets owned by
  "OnComplete")                    └─ AsioPoller::Poll()               asio, driven by
  │                                    └─ io_context.poll()            libcurl multi's
  └─► task registered with             (non-blocking: runs only        socket-action API
      curl_multi_add_handle             already-ready handlers)
                                       └─ curl_multi_socket_action
                                          per ready fd / timeout
                                       └─ CheckMultiInfo():
                                          completed transfers →
                                          Pawn forward fires here
```

- **Registration:** the plugin's `curl_easy_perform` native doesn't perform anything — it resolves the named Pawn callback (`MF_AmxFindPublic`), hands the configured easy handle to the multi stack (`curl_multi_add_handle`), and returns within the same native call. In-flight handles refuse a second `perform` or a `reset` — both were use-after-free generators before they were guarded.
- **Progress:** each frame, KTPAMXX's module frame callback gives the module one bounded slice: `io_context.poll()` dispatches whatever socket events are already ready (never waits), and libcurl's socket-action API is told exactly which fds moved. An idle frame costs a few checks; a busy frame costs the work that was already ready.
- **Completion:** finished transfers surface in `CheckMultiInfo`, which fires the plugin's forward *on the game thread, inside the frame callback* — so plugin callback code needs no locking and can safely touch game state.
- **Timers:** libcurl's timeout requests map onto asio deadline timers, polled by the same loop.

#### Socket ownership (the 1.3.14 contract)

libcurl's socket-action API makes the application own socket readiness monitoring, and this module makes asio own the actual sockets: `socket_map_<fd → asio socket>` holds them, and destroying a map entry closes the fd. That coupling is what made the pre-1.3.14 bug so damaging — `CURL_POLL_REMOVE` (libcurl saying "stop *watching* this fd") was handled by erasing the map entry, which *closed* an fd libcurl had parked in its keep-alive cache.

The current contract, worth preserving verbatim for future maintainers:

- `CURL_POLL_REMOVE` on a curl-owned socket cancels its pending asio waits but **keeps the socket open in the map**. Cancelled handlers arrive with `operation_aborted` and must early-return (without that, every keep-alive REMOVE would report a socket error to libcurl and kill the cached connection).
- `CurlCloseSocketCallback` — libcurl's explicit close notification — is the **single place an fd is ever closed**.
- c-ares (async DNS) sockets are the exception: c-ares owns those fds and never issues a close callback, so they are `release()`d from asio and erased on REMOVE.
- Each fd's map entry carries an identity object (`SocketData`, held by `shared_ptr`); a handler bound to a previous generation of a reused fd number checks identity before acting, so late completions can't touch the fd's new occupant.
- `SocketData` also records which directions currently have an asio wait pending (`read_armed` / `write_armed`, since 1.3.17). That is separate state from the action libcurl last requested, and conflating the two is what stalled transfers before 1.3.17. A handler clears its own direction's flag when it runs, and re-arming goes through `ArmWaits()`.
- Destruction order is load-bearing: the poller (and its `io_context`) must outlive the curl manager, because kept-alive sockets destruct against the `io_context` they were created on.

#### Shutdown

`OnAmxxDetach` drains in-flight transfers with a bounded wall-clock loop (legitimate completions still fire with valid engine pointers), then sets the module-wide `g_amxxcurl_detached` atomic, detaches remaining tasks from the multi, shuts the multi down (`curl_multi_cleanup` while libcurl globals are still alive — ordering fixed in 1.3.15), and only then runs `curl_global_cleanup`. An `atexit` handler registered at singleton construction guarantees the detached flag is set before static destructors run even if detach never happens — the belt-and-suspenders layer under the structural `KTP_ExtensionShutdown` fix, kept because it costs nothing and covers unknown exit paths.

</details>

---

### Layer 5: DODX Stats Module

**Included in:** KTPAMXX (`modules/dod/dodx`; ships as its own artifact, `dodx_ktp_i386.so`, so the fleet DODX build can legitimately differ from the core's)
**Version:** see the fleet version table. The module self-reports `product.version` plus the repository commit count as a fourth field, so two cuts under one `product.version` are told apart by that count; a version in a CHANGELOG heading is not necessarily what a binary reports.
**Purpose:** Day of Defeat weapon stats, shot tracking, control-point state, HLStatsX integration, score persistence, and the per-shot and per-usercmd measurements the capture streams are built on

The companion plugin is `stats_logging.amxx` (`plugins/dod/stats_logging.sma` plus `plugins/dod/ktp_stats_capture.inc`), which turns DODX's forwards and natives into log lines for the stats daemon. It is built from the same repository, versioned on its own line, and shipped as its own artifact.

**Activation order is a hard constraint.** AMXX resolves natives when a plugin loads. A plugin compiled against a newer `dodx.inc` and activated ahead of the module that exports the new native does not degrade, it fails to load. The nightly swap applies modules before plugins, so staging both for the same restart is safe; staging a plugin alone against an older module is not. The reverse constraint applies at the engine boundary: DODX checks the ReHLDS API version itself and refuses to register its hooks on an older engine (see Layer 3, "The ReHLDS API version gate").

<details>
<summary><b>DODX Extension Mode: The Complete Rewrite</b></summary>

#### Why DODX Needed Rewriting

Original DODX relied heavily on Metamod:
- Used Metamod's `pfnPlayerPreThink` hook for shot detection
- Called `gpGlobals` directly via Metamod
- Registered for `TraceLine` via Metamod hooks
- Used Metamod's `StartFrame` for entity cleanup

**In extension mode, none of these work.** DODX v2.4.0+ was completely rewritten.

#### New ReHLDS Hook Handlers

```cpp
// modules/dod/dodx/moduleconfig.cpp - DODX_SetupExtensionHooks() (condensed)

// Stats loop; also initializes players (replaces ClientPutInServer_Post)
hc->SV_PlayerRunPreThink()->registerHook(DODX_OnPlayerPreThink, HC_PRIORITY_DEFAULT);

// Map change: stop message processing and drop per-map pointers first
hc->PF_changelevel_I()->registerHook(DODX_OnChangelevel, HC_PRIORITY_DEFAULT);

// Hit detection, grenade/rocket tracking, per-shot capture (read-only post hook)
hc->PF_TraceLine()->registerHook(DODX_OnTraceLine, HC_PRIORITY_DEFAULT);

// Per-packet client command state for the per-shot record
hc->SV_EstablishTimeBase()->registerHook(DODX_OnEstablishTimeBase, HC_PRIORITY_DEFAULT);

// Movement-code player sounds, for the footstep half of the move census
hc->SV_StartSound()->registerHook(DODX_OnStartSound, HC_PRIORITY_DEFAULT);

// Entity free, for the grenade entity lifecycle
hc->ED_Free()->registerHook(DODX_OnEdictFree, HC_PRIORITY_DEFAULT);

// Map start: first-edict pointer, control-point entity scan, per-map resets
hc->SV_ActivateServer()->registerHook(DODX_OnSV_ActivateServer, HC_PRIORITY_DEFAULT);

// Disconnect (replaces FN_ClientDisconnect)
hc->SV_DropClient()->registerHook(DODX_OnSV_DropClient, HC_PRIORITY_DEFAULT);

// Entity packs sent to each client, for the aim-vs-transmission counters
hc->SV_CreatePacketEntities()->registerHook(DODX_OnSVCreatePacketEntities, HC_PRIORITY_DEFAULT);
```

Before registering anything the function copies the engine function table and takes `gpGlobals`, the hookchain registry and the message manager from KTPAMXX's module API (`MF_GetEngineFuncs`, `MF_GetGlobalVars`, `MF_GetRehldsHookchains`, `MF_GetRehldsMessageManager`), checks the ReHLDS API version, and resolves the engine's named rewind APIs. Notes for a maintainer:

- Every handler that observes engine work is post-style: it calls `chain->callNext()` first, reads the result and changes nothing the engine sends.
- `DODX_OnSV_DropClient` calls the chain first on purpose. DODX registers from `OnAmxxAttach`, before the core registers its own `SV_DropClient` hook, so DODX sits outermost and its slot cleanup runs after the core has fired `client_disconnected` while the slot is still in game. Plugins save stats in that forward. Re-check the order if either registration moves.
- The module attaches after the boot map has already activated, so `SV_ActivateServer` is missed for the first map. The setup function therefore runs the same initialization inline (first-edict pointer, player slots, BSP map info, control-point owner sync). A change to per-map initialization has to be made in both places.
- There are no `ClientConnected`, `SV_Spawn_f` or `RegUserMsg` registrations. Handlers with those names survive in the file as dead code; bot detection uses `FL_FAKECLIENT` and player init happens in PreThink.
- Two periodic jobs run from KTPAMXX's module frame callback (`MF_RegModuleFrameFunc`) rather than from a hook: the control-point identity resolver and the control-point owner sync, both described below.

#### Shot Tracking: CurWeapon Message Handler

Shot detection uses the `CurWeapon` message handler (clip-decrement detection) as the single authoritative source: DODX caches each player's current clip and treats a decrement of exactly one (two for the MG42, as upstream DODX always has) as a shot. Any other clip change is not counted, so the shot count is a lossy denominator rather than a complete count of trigger pulls. The handler runs through KTPAMXX's per-message-id hook path, not an engine hook. The original button-state PreThink path was disabled in v2.7.1 because both methods ran simultaneously in extension mode, double-counting every shot and inflating HLStatsX accuracy stats.

The message is applied by `KTPApplyCurWeapon` (`KTPCurWeapon.h`). The in-hand weapon and the tracked clip follow every CurWeapon message whether or not stats are paused; only the shot count waits for stats to be live. Before November 2026 the whole message was dropped while stats were paused, and the round freeze pauses stats, so a player who respawned into a new class during the freeze kept the previous life's weapon as his current one until the next message, and hits, damage and frag context were booked to a gun he no longer held.

Hit attribution comes from the `PF_TraceLine` hookchain — registered as a **post** hook that calls `callNext()` first and only *reads* the result, never modifies it, so it structurally cannot interfere with the wall-penetration behavior this whole architecture exists to protect. Player-vs-player traces record the hitgroup for headshot stats; traces from player-owned projectile entities drive grenade/rocket tracking and the explosion forwards. The projectile classname is compared with `strcmp` on purpose: `ALLOC_STRING` does not intern in GoldSrc, so a cached `string_t` compare never matches, and an earlier attempt to use one silently disabled grenade tracking.

#### Kill weapon attribution

The weapon a kill is reported under has to be the one the engine logged, because the stats daemon joins DODX's frag marker to the engine's stock kill line on the weapon name. Two messages describe a kill and they arrive in either order: the victim's `Health` (which the Damage hook sees) and `DeathMsg`. The Damage hook can only read the attacker's held weapon, which is not always what the engine logged (a weapon switch, a respawn into a new class, a butt or bayonet hit). Since November 2026 a kill the Damage hook sees first is held (`KTPKillHold.h`) until `DeathMsg` names the weapon, and the held report is then released under the engine's weapon. DoD sends that weapon as a byte id, not a logname string; reading it as a string resolved to weapon 0 every time, which is why the first two attempts at this fix had no effect in production.

#### Safety Hardening

Extension mode required extensive safety checks:

```cpp
// dodx.h - ENTINDEX_SAFE: pointer arithmetic instead of an engine call
inline int ENTINDEX_SAFE(const edict_t *pEdict)
{
    if (!pEdict || !g_pFirstEdict)
        return 0;
    return static_cast<int>(pEdict - g_pFirstEdict);
}

// moduleconfig.cpp - g_bServerActive gates all processing across a map change
static void DODX_OnChangelevel(/* chain, s1, s2 */)
{
    g_bServerActive = false;      // stop message processing
    g_pFirstEdict = nullptr;
    mObjects.Clear();             // control-point edict pointers go stale
    g_cpOrderingFinalized = false;
    DODX_ForgetCPIdentity();
    g_grenades.clear();
    DODX_ClearGrenadeEntityTracker();   // no removal events are fabricated
    chain->callNext(s1, s2);
}
// g_bServerActive goes true again in DODX_OnSV_ActivateServer.

// dodx.h - CHECK_PLAYER reads the players[] array directly
#define CHECK_PLAYER(x) \
    if (x < 1 || x > gpGlobals->maxClients) { \
        MF_LogError(amx, AMX_ERR_NATIVE, "Player out of range (%d)", x); \
        return 0; \
    } else { \
        CPlayer* _pCheck = &players[x]; \
        if (!_pCheck->ingame || !_pCheck->pEdict || _pCheck->pEdict->free || FNullEnt(_pCheck->pEdict)) { \
            return 0; \
        } \
    }
```

The changelevel handler does not flush stats and deliberately does not zero the team scores: KTPMatchHandler reads them in its own changelevel hook, so they are zeroed in `DODX_OnSV_ActivateServer` instead, after plugin hooks have run. One consequence of clearing `mObjects` here is that from the changelevel until the next map's entity scan every control-point index is out of range, and a CP-indexed native called in that gap raises a native error that aborts the calling public. A plugin that reads CP data at a match or map boundary has to check `dodx_objectives_get_num()` first.

</details>

<details>
<summary><b>HLStatsX Integration Natives (v2.5.0+)</b></summary>

#### Stats Separation: Warmup vs Match

The key innovation is separating warmup kills from match kills:

```pawn
// Flush all player stats to log (for warmup → match transition)
// Stats are logged WITHOUT match_id, then cleared
native dodx_flush_all_stats();

// Reset all player stats (clear counters without logging)
native dodx_reset_all_stats();

// Set match ID for correlation with HLStatsX
// All subsequent log lines will include this ID
native dodx_set_match_id(const matchId[]);

// Get current match ID
native dodx_get_match_id(output[], maxlen);

// Pause/unpause stats collection (v2.7.4)
// When paused, kills, damage, shots, and ObjScore are not tracked
// Used by KTPMatchHandler for round-freeze filtering
native dodx_set_stats_paused(paused);

// Set player's team name in private data
native dodx_set_pl_teamname(id, const szName[]);

// Broadcast TeamScore message to all clients (v2.6.2)
native dodx_broadcast_team_score(team, score);

// Set custom team name on scoreboard (v2.6.2)
// Note: Client-side DoD hardcodes "Allies"/"Axis" - this may not work
native dodx_set_scoreboard_team_name(team, const name[]);
```

**Pausing gates more than accumulation.** `dodx_set_stats_paused(1)` gates the module's message hooks, so while paused `dod_damage_pre` stops firing (and with it any plugin that modifies damage there), along with `client_damage`, the Damage-path `client_death`, score events, the CurWeapon-driven `dod_client_weapon_fire`, and the PreThink-polled forwards (team/class change, prone, stamina, weapon pickup). `DeathMsg`-path `client_death` still fires, and the TraceLine grenade/rocket forwards are not gated. Two things are exempt by design: the in-hand weapon and clip keep following CurWeapon (see above), and a score that was accepted before the pause is still delivered. `Client_ObjScore` defers `client_score` / `dod_score_event` by a quarter second so the control point can be resolved after `SetObj` arrives; a round-winning capture starts the round freeze inside that window, so the deferred send runs ahead of the pause gate.

#### Match Workflow Integration

The shape of the sequence (KTPMatchHandler's real implementation has more exits and resets per player rather than globally at some boundaries; see its source):

```pawn
// In KTPMatchHandler - when match goes LIVE
public OnMatchStart() {
    // 1. Flush warmup stats (logged without match_id)
    dodx_flush_all_stats();

    // 2. Clear all counters for fresh start
    dodx_reset_all_stats();

    // 3. Set match context for HLStatsX
    //    (KTPMatchHandler's generate_match_id(): "<unixtime>-<short hostname>")
    new matchId[64];
    formatex(matchId, charsmax(matchId), "%d-%s", get_systime(), shortHostname);
    dodx_set_match_id(matchId);

    // From now on, all kills/deaths logged with match_id
}

public OnMatchEnd() {
    // Flush match stats (logged WITH match_id)
    dodx_flush_all_stats();

    // Clear match context
    dodx_set_match_id("");
}
```

#### Log Line Format

**Without match_id (warmup):**
```
"Player<uid><STEAM_ID><Allies>" triggered "weaponstats" (weapon "garand") (shots "15") (hits "8") (kills "2") (headshots "1") (tks "0") (damage "312") (deaths "1") (score "4")
```

**With match_id (during match):**
```
"Player<uid><STEAM_ID><Allies>" triggered "weaponstats" (weapon "garand") (shots "15") (hits "8") (kills "2") (headshots "1") (tks "0") (damage "312") (deaths "1") (score "4") (matchid "1734355200-ATL1")
```

A `weaponstats2` line with per-hitgroup counts follows each `weaponstats` line. Two accounting rules behind these lines changed in autumn 2026 and are easy to break again. `dodx_reset_all_stats()` now also clears the module's cached copy of the engine's last objective score (`savedScore`); it previously survived the reset, so the first score message of a new half computed its delta against the old value and booked a negative score onto whatever weapon the player held. And `get_user_wstats` returns a row for a weapon that scored points without firing: objective points are credited to the weapon in hand when the score message arrives, and the old "no shots, no row" rule dropped a capture made with a weapon the player had not fired that half.

#### New Forward

```pawn
/**
 * Called for each player when stats are flushed.
 * Use this to perform additional logging or processing.
 *
 * @param id    Player index
 */
forward dod_stats_flush(id);
```

</details>

<details>
<summary><b>Score Persistence Support (2.7.17+) & Later Additions</b></summary>

#### Mid-Match Disconnect/Rejoin Score Persistence

KTPMatchHandler can save a player's frags and deaths when they disconnect mid-match and restore them exactly on rejoin. DODX provides the module half:

```pawn
// Independent death count observed via the DeathMsg broadcast hook —
// used as a cross-check against the engine's own scoreboard value
// before a save is trusted
native dodx_get_observed_deaths(id);

// Write a player's death count into engine private data (zeroes both
// counters atomically when used as a go-live baseline)
native dodx_set_user_deaths(id, deaths);

// Push one player's current scoreboard row to all clients after a restore
native dodx_broadcast_scoreboard(id);
```

The design point worth understanding: the two death counts come from **independent mechanisms**, and the validation gate compares them before persisting anything.

- The *scoreboard* values live in engine private data — score and deaths are integers at a known offset into the player's pdata. The Linux offset carries a small adjustment that is a fixed constant, overridable in `addons/ktpamx/configs/dodx.ini` (`score_deaths_offset`, and separately `pdata_offset` for the ammo array; each accepts 4 or 5). Neither is auto-detected: the detection heuristic produced false positives, a wrong write here corrupts the scoreboard, and the ammo-offset detector was removed outright in August 2026 in favour of a measured constant.
- The *observed* count is DODX's own tally, driven from the DeathMsg broadcast hook, structurally gated to exactly-once per life (a per-player flag set on the first counted death, re-armed on spawn).
- On save, the gate compares them. Agreement (or the one benign single-event divergence the two mechanisms legitimately produce) validates the save; anything else — the signature of a pdata struct shift after a game or OS update — refuses it. A wrong score is never restored; the failure mode is one player's score not persisting.
- `dodx_set_user_deaths` writes pdata **and re-baselines the observed counter to the same value**, so a restore followed by a second disconnect validates cleanly, and the go-live baseline (`dodx_set_user_deaths(id, 0)`) zeroes both counters atomically.
- `dodx_broadcast_scoreboard(id)` pushes that player's restored values to clients using DoD's exact native `ScoreShort` message layout (derived by disassembling the game DLL's own kill handler), emitted directly from C++ — the Pawn-side message path proved crashy for this use.

Getting this subsystem production-ready took a three-month arc (see DEVELOPMENT_HISTORY, May-July 2026): the observed counter never reset in extension mode (its reset lived in a Metamod-only code path), the death dedup was one-directional, and the gate initially demanded exact equality between counters that legitimately differ by one. All fixed across KTPAMXX 2.7.20-2.7.22 and KTPMatchHandler 0.10.142-0.10.144; declared live in production 2026-07-13 after a validation sweep with zero rejections and exact save/restore round-trips.

#### Other 2026 Additions

```pawn
// Per-shot forward (2.7.18) — fires on every shot with engine gametime
forward dod_client_weapon_fire(id, weapon, Float:gametime);

// Engine-authoritative half-clock remaining (2.7.23)
native Float:dodx_get_round_time();
```

`dod_client_weapon_fire` dispatches from `saveShot()` — the single chokepoint both the clip-decrement path and the projectile/melee paths funnel through — so it fires for shots that hit nothing as well as hits; firearm-only consumers filter by weapon id. It inherits the clip-decrement rule's limits (no dry fire, suppressed while stats are paused), and it does fire for bots whenever bot ranking is enabled. `dodx_get_round_time` reads the round-start time from the game-rules object (offsets resolved from shipped gamedata at load) and computes remaining time from `mp_timelimit`; during a clan-restart countdown it projects from the scheduled restart-completion time instead, which is the moment the client HUD clock rebases — that projection is what lets a broadcast overlay's clock match what players see. Both fail soft (`-1.0` / logged return-0) rather than aborting the calling plugin.

**August 2026 additions:**

- **BSP control-point parser rework (2.7.25/2.7.26).** `controlpoints_init` consumers (KTPScoreTracker, the capout-recovery path) depend on DODX's view of the map's control points matching the game DLL's. The parser now returns every `dod_control_point` rather than only those carrying a `point_index` key, consumes origin matches one-to-one instead of many-to-one, distinguishes "no `point_index` key" from an explicit `-1`, clamps and *logs* out-of-range owners, and treats an unreadable BSP as an I/O failure instead of concluding the map data is bad.
- **Per-usercmd aim and ground-contact sampling (2.7.27), and match-scoped weapon-fire batching (2.7.28).** DODX records raw movement/aim geometry per usercmd and exposes it to plugins (`dodx_get_aim_stats` and relatives); KTPMatchHandler drains it into the match-telemetry uploads. The division of labor is a deliberate policy for a public codebase: this layer measures and reports **geometry only** — everything that judges the numbers lives server-side in the private anti-cheat backend, so nothing in this repo encodes a threshold worth evading.

</details>

<details>
<summary><b>Control Points: Identity, Ownership and Zones (2026-08 onward)</b></summary>

DODX keeps one flat array of control points (`mObjects`) and exposes it through `dodx_objective_get_data` / `dodx_area_get_data` and the `controlpoints_init` forward. Three mechanisms keep that array honest in extension mode, where the `InitObj` message the Metamod build relied on is missed.

#### Identity comes from the game DLL

`CP_index` is the 1-based control point number and always equals array position + 1. The array's order has to match the index the game DLL uses in its own `SetObj` messages, or a capture lands on the wrong flag.

The entity scan in `DODX_OnSV_ActivateServer` runs before the DLL has assigned anything: the control point master claims its points about two seconds of game time after the map loads. Ordering was therefore first inferred from the BSP `point_index` key, which a substantial share of maps do not carry. `DODX_ResolveCPIdentityFromDLL` replaces the inference. It runs from the module frame callback, waits for the master to claim its points, and reorders `mObjects` from the master's own control point array, matching each entry to an edict by private-data pointer. It commits only on a complete one-to-one match, retries until a per-map deadline, and otherwise leaves the scan order alone. Things to know:

- The DLL's set is authoritative and is not always every `dod_control_point` entity on the map. A point the master never claims is dropped from the array.
- A map with more than one `dod_control_point_master` is refused, not guessed at. One flat index space cannot represent grouped masters, so the resolver keeps the scan order and logs why.
- `controlpoints_init` fires a second time only when the resolve actually changes the order. Consumers must re-read their data there and not cache from the first fire.
- `dodx_cp_identity_resolved()` reports whether the array is in the DLL's index space on this map. It returns 0 while the resolve has not landed, when it gave up, and under Metamod. Read it at the point of use: on a map whose scan order was already right the latch flips to 1 with no second `controlpoints_init`.
- The Linux `CControlPoint` private-data layout carries one more leading int than the struct DODX used until August 2026, so every field from the owner down read its neighbour. Windows was unaffected, which is why this only showed in production. The struct now matches the shipped gamedata offsets (`entities.games/dod/offsets-ccontrolpoint.txt`), which is the reference to compare against if a game update moves it again.

#### Ownership is re-seeded after a round restart

The DLL resets each point to its default owner on a round restart but sends nothing extension mode can intercept. Without a correction, `CP_owner` reported pre-restart ownership from round two onward on maps with default-owned flags. `DODX_SyncCPOwnersFromDLL`, also on the module frame callback, polls each point's own team field about twice a second. A point is armed once the DLL is known to have stamped it (the field reads zero until then, and copying that would wipe the BSP-seeded defaults); after that any divergence between the DLL's value and DODX's `owner` is corrected and `controlpoints_init` fires again. The sync writes `owner` only. It never touches `default_owner`, and never fires `dod_control_point_captured`, which would invent captures in the stats.

`CP_owner` is the current holder and is 0 for a point nobody has taken since the last reset; the map's authored owner is `CP_default_owner`. A consumer that wants "who holds this flag right now, including flags that open owned" needs both.

#### Zones and bounding boxes

`dodx_area_get_bounds(index, mins, maxs)` and `dodx_get_user_bounds(id, mins, maxs)` return the world-space bounding box of a capture zone and of a player. They exist because the usual way to ask (fakemeta's `pev`) is not available: the fleet loads only `reapi`, `dodx` and `amxxcurl`, and a plugin that includes `fakemeta.inc` compiles cleanly and then fails to load. The flag prop and its capture trigger are separate entities and are often far apart, so "was this player on the point" has to be a containment test against the zone, box against box (the engine decides trigger membership by bounding-box overlap, not by origin). A zero-volume zone returns 0 rather than an empty box that would silently match nothing.

#### The scoring clock

`dodx_get_score_tick_time()` and `dodx_get_score_tick_period()` read the control point master's periodic-points timer: the absolute game time of the next territorial award and the nominal period. The DoD client shows neither, so this is the one piece of live match state an overlay cannot get by watching the screen. Both return -1 on any failure (no master, master inactive, offsets unresolved). The period is nominal, not a phase: the master awards on its own think interval, so extrapolating from the period alone drifts.

</details>

<details>
<summary><b>Per-Shot Capture (2026-08 onward)</b></summary>

DODX records what the server computed for each shot and hands it to plugins through a family of natives. The principle stated in `KTPShotGeom.h` governs all of it: this is a sensor. It reports measurements, applies no threshold, computes no ratio and reaches no conclusion. What a consumer does with the numbers is not this layer's business, and nothing that judges them belongs in this repository.

#### Why the capture is in the trace hook and the read is in the fire forward

The bullet trace runs inside the engine's lag-compensation window, so the positions it sees are the rewound ones. `dod_client_weapon_fire` is dispatched later, from the CurWeapon message, after the world has been restored. So the trace hook captures and the forward only reads.

Pairing a read with its own shot is done with a per-player usercmd ordinal (`cmdSeq`, incremented in DODX's PreThink hook body), not with a game-time comparison. Trace time and read time are a usercmd apart, so a time-equality guard rejects every real shot and a tolerance re-admits stale samples. On top of the ordinal:

- Every read is **destructive**. A captured sample is returned at most once.
- Capture is **first-wins** within a usercmd.
- The reader passes the forward's weapon id, which must match what the shooter held at trace time.
- Any guard failure returns 0, and the consumer records NULL. A stale value is never substituted.

Call these natives only from inside a `dod_client_weapon_fire` handler, before the handler runs any trace of its own, and only for hitscan firearm ids.

#### The natives

| Native | What it returns |
|---|---|
| `dodx_get_shot_geom(id, weapon, geom[6])` | Angular error between the traced ray and the line to target centre, range, the target's bearing rate and its averaging gap, hitgroup, trace start offset |
| `dodx_get_shot_target(id, weapon, target[16])` and `target2` / `target3` / `target4` | The target's state at trace time (entity index, health, dead flag, team), the shooter's team, ping and loss, trace counts for the usercmd, trace fraction and solid/damageable flags, and the client's interpolation and dropped-command figures for that packet. `target2` adds the shooter's stance, punch angle, speed and stamina; `target3` adds the hitgroup; `target4` adds how far lag compensation had moved the target |
| `dodx_get_shot_rewind(id, rw[3])` | The lag-compensation record for the shot's usercmd: flags, applied depth and wanted depth in milliseconds |
| `dodx_get_shot_traces(id, traces[1])` | How many traces the shooter owned in that usercmd, readable when no player was hit |
| `dodx_get_shot_miss(id, ray[13])` | The ray of the usercmd's first shooter-owned trace, whatever it hit |

The geometry stash and the target stash are independent, so the two can have separate consumers without one starving the other. The `target2`/`3`/`4` variants exist because a caller passes a fixed-size array: widening an existing native would overflow an older plugin's buffer, so each extension got a new name and the old ones are unchanged.

`dodx_get_shot_rewind` and `target4`'s shift value come from two named engine APIs, `ktp_rewind_v1` and `ktp_rewind_shift_v1`, resolved through the engine's `GetPluginApi` at attach and retried at each map start. The headers under `public/resdk/engine/` are byte mirrors of the engine's and are diffed in CI. On an engine without an API the fields read -1 and everything else keeps working; no ReHLDS API version bump was needed. The rewind record is stamped in the PreThink hook body, which runs inside the packet's lag-compensation window, so it belongs to the usercmd whose traces ran against it and exists for misses as well as hits.

`SV_EstablishTimeBase` is hooked for the per-packet figures (interpolation, dropped and backed-up commands). Bots have no packets, so those cells are always -1 for them.

</details>

<details>
<summary><b>Per-Usercmd Census Sensors and the Grenade Lifecycle (2026-08 onward)</b></summary>

Three more measure-only instruments sit beside the per-shot capture. Each is read with a get native and cleared with a separate reset native, so a consumer reads, ships, and only then resets; a failed flush does not discard the window.

- **Aim and ground contact** (`dodx_get_aim_stats`, `dodx_get_aim_window`, `dodx_reset_aim_stats`): sampled once per usercmd from PreThink. Counters reset on connect and disconnect so a substitute never inherits the previous occupant's numbers.
- **Move census** (`dodx_get_move_stats`, `dodx_get_move_hist`, `dodx_get_move_geom`, `dodx_reset_move_stats`): per-player movement-state histograms and the footsteps the server emitted for the player. The footstep half comes from the `SV_StartSound` hook. ReAPI exposes that chain to Pawn too, but it would dispatch a forward for every sound on the server; DODX filters to player-movement sounds with one integer compare and never enters the VM. `dodx_get_move_geom` returns the histogram bucket count and width, which a consumer should store with every row so a later change of width cannot silently reinterpret old data.
- **Aim versus transmission** (`dodx_get_aim_vis_stats`, `dodx_reset_aim_vis_stats`): a per-player sampling census built on the `SV_CreatePacketEntities` hook. The include documents how each cell must be read.

**Grenade entity lifecycle.** The older `dod_grenade_explosion` forward is a TraceLine heuristic and is not proof of a detonation. `dod_grenade_entity_tracked` fires once when DODX first sees a live grenade entity in a trace, keyed by entity index and serial, and `dod_grenade_entity_removed` fires once from the `ED_Free` hook for the same identity. Removal is generic and is never labelled a detonation. The tracker is bounded; an entity it cannot admit produces `dod_grenade_entity_tracker_drop` so a consumer can count the loss, and a map change clears the tracker without fabricating removal events. Only hand, stick and Mills grenades are tracked.

**Other natives added in this period:** `dodx_get_grenade_ammo_index` (the ammo slot for a grenade type, resolved per map from what the game reports and logged once per map; -1 on failure), `dodx_send_ammox` (rejects an out-of-range slot instead of clamping it, since slot 0 is a real ammo type), `dodx_give_grenade` (returns 2 when the player already holds one, so a benign refusal is distinguishable from a real one), `dodx_is_deployed`, and a set of `dodx_test_dispatch_*` natives that fire each forward directly for the test harness.

</details>

<details>
<summary><b>stats_logging and the Capture Streams (2026-08 onward)</b></summary>

`stats_logging.amxx` began as the stock per-weapon `weaponstats` logger. Since August 2026 it also carries the capture producer (`ktp_stats_capture.inc`): a set of typed event streams written to the game log for the stats daemon. The plugin states facts and leaves classification to the query layer.

#### Streams, manifest and health

Each stream is an event type with its own per-type sequence number scoped to (match, half). The set at the time of writing: frag context, damage, position samples, assists, life boundaries, cap breaks, flag state and position, objective attempts, team membership, grenade entities, grenade throws, shots, shot misses, score events, duels, player state, the move census and the aim-versus-transmission census.

- At the start of each half the plugin logs a `KTP_CAPTURE_MANIFEST` line: producer version, schema contract number (`KSC_SCHEMA_CONTRACT`), the capability list (`KSC_CAPABILITIES`), cadences and buffer sizes. The manifest is re-logged every ten seconds while the half is live, because it is a single UDP line and losing it once cost a whole half of gated streams.
- At the end of each half it logs one `KTP_CAPTURE_HEALTH` line per stream: attempted, enqueued, dropped and emitted counts. This is what lets the daemon reconcile what it received against what was produced.
- **A new stream is gated by its capability name, not by the schema number.** A daemon that sees an unknown schema refuses the whole manifest and every gated stream for that half; one that sees an unknown capability loses only the stream it cannot read. Bump `KSC_SCHEMA_CONTRACT` only for a change to the storage contract of an existing stream, and deploy the daemon side first.
- Events outside a tracked match are logged with an explicit sentinel (`matchid "-"`, `half "0"`, `sequence "0"`), take no sequence, and are not charged to any half's health counters.
- The producer context comes from KTPMatchHandler's `ktp_match_start` forward and must agree exactly with `dodx_get_match_id()` before anything is emitted as tracked. The plugin never infers a half.

#### Buffers and gap repair

Lines are buffered and flushed on timers rather than logged from inside hot forwards. Shots have their own ring and their own one-second flush, because the shot rate in a fight is an order of magnitude above what the shared buffer is sized for and a burst must never evict a damage or cap-break line. Life boundaries and shot misses also have their own rings. Every buffer counts its drops and truncations, and those counts reach the health line.

Every tracked data line also goes into a retention ring keyed by (stream, sequence). When the daemon sees a hole in a stream's sequence it sends `ktp_capture_resend <stream> <seq,...>` over rcon; the plugin logs the line again marked as resent, and the daemon admits it only while that sequence is still missing.

#### Cvars

| Cvar | Default | Purpose |
|---|---|---|
| `ktp_stats_capture` | 1 | Master switch for the capture producer |
| `ktp_stats_shots` | 1 | Kill switch for the shot stream, independent of the master switch |
| `ktp_stats_shot_detail` | 0 | Adds the per-shot diagnostic fields (the `dodx_get_shot_target*` and rewind reads) to each shot row. Off by default: it costs a native call per shot and widens the line |

`ktp_stats_shot_detail` is not meant to be set by hand. DODX knows a match id but not a match type, so the policy lives with the plugin that does: KTPMatchHandler owns `ktp_shot_detail_types`, a bitmask of `(1 << MatchType)`, and raises `ktp_stats_shot_detail` when a match of an enabled type goes live and forces it back to 0 on every teardown path and at `plugin_init`. The shot row itself is written either way; only the diagnostic fields depend on the cvar. The shot stream is the accuracy denominator, so it and the hit stream must be sampled together or not at all.

#### Extension-mode traps this plugin has already hit

- **`register_message` handlers are never dispatched in extension mode.** Only `register_event`, core and module handlers are served by the ReHLDS message manager. The core now refuses and logs such a registration; use `register_event`.
- **A task armed from `controlpoints_init` is wiped on a map change.** That forward runs before the extension-mode reload clears the task list, so only the boot map kept the task. Arm repeating or deferred work from `plugin_cfg`, which runs after the clear.
- **`log_message()` from inside `controlpoints_init` does not reach the game log**, while `log_amx()` at the same moment does. Defer the emit.
- **A `set_task` callback must be `public`.** A `stock` callback compiles, registers and never fires.
- **Task ids must be unique across the include.** Two tasks sharing an id once let a `remove_task` cancel the shot flush; a contract test now rejects duplicates.
- **Including a module's `.inc` that the fleet does not load compiles and then fails at load** (`fakemeta`, `dodfun`). The module table is resolved at load time.
- **The plugin must call `KTP_RegisterVersion`** or it is invisible to `amx_ktp_versions` and to runtime deploy verification.

</details>

---

### Layer 6: Application Plugins

#### How the Plugins Fit Together

KTPMatchHandler is the hub; most other plugins either consume its events or gate their behavior on its state:

```
        ┌─ ktp_match_start / ktp_half_end / ktp_match_end / ktp_match_aborted ─┐
        │   (multi-forwards fired by KTPMatchHandler; signatures declared in   │
        │    ktp_matchhandler.inc since 0.10.188)                              │
        ▼                           ▼                              ▼
  KTPHLTVRecorder             KTPScoreTracker                KTPCvarChecker
  (match-window log markers,  (per-capture scoring scoped    (net-settings snapshot and
   HLTV health check at        to the active match id)        ktp_net_flush at each
   start)                                                      boundary, since 7.43)

  KTPMatchHandler ── ktp_match_competitive cvar ──► KTPCvarChecker
        │                 (competitive-only rules, e.g. hud_takesshots,
        │                  reset on every match end since 0.10.143)
        │
        ◄── ktp_cvar_get_blocked() native ── KTPCvarChecker 7.41+
        │        (.ready refused and go-live held while a client is
        │         blocking cvar corrections; optional, native-filtered)
        │
        ├── ktp_is_match_active() native ──► KTPPracticeMode (auto-exit on match start)
        │                                    KTPAdminAudit (.changemap blocked mid-match)
        │
        └── DODX natives (stats flush/reset, match id, score persistence)

  Shared by everything: ktp_discord.inc (one relay config, one embed path)
                        ktp_version_reporter.inc (rcon amx_ktp_versions)
```

The dependency rules are deliberate: forwards and cvars are fire-and-forget (a missing consumer costs nothing), and the native dependencies are optional in both directions: PracticeMode filters `ktp_is_match_active` when MatchHandler is absent (1.4.6), and MatchHandler filters `ktp_cvar_get_blocked` when CvarChecker is absent or older than 7.41 (0.10.172). `ktp_match_aborted` covers the two closes that produce no result (a second-half `.cancel` and `.forcereset`); it is deliberately a separate forward from `ktp_match_end`, which stats consumers treat as a finished match. Every plugin can load, run, and unload independently — a property the per-map `plugin_init` re-fire makes mandatory, since load order is only guaranteed by `plugins.ini` ordering.

#### KTPMatchHandler

**Repository:** [github.com/afraznein/KTPMatchHandler](https://github.com/afraznein/KTPMatchHandler) — **Version:** see the fleet version table — **License:** MIT

The competitive match orchestrator. Handles workflow (start → confirm → ready → live → half → end), the tech-only pause system, OT, score persistence (both across map changes and across mid-match disconnect/rejoin), and Discord embeds. Talks to DODX for stats, the KTPAntiCheat backend for match session linkage (v0.10.115+) and a go-live roster report (0.10.181+), KTPCvarChecker for the blocked-client ready gate (0.10.172+), and the Discord Relay for embeds.

<details>
<summary><b>Match workflow & types</b></summary>

```
PRE-START → both teams .confirm
PENDING   → players .ready (per-type quorum, periodic reminders, .status query;
            a client blocking cvar corrections is refused, see below)
START     → match_id minted, warmup stats flushed + reset, stats paused,
            map config exec'd at +50ms (deferred from cmd_ready since 0.10.113 to
            avoid blocking clc_stringcmd dispatch), clan restart issued
LIVE      → on the game's RoundState=1 after the clan restart (0.10.176):
            stats resume, KTP_MATCH_START logged; tech pause available, score
            tracking per half, KTPAC API announce + roster report
HALF/END  → stats flushed, KTP_HALF_END / KTP_MATCH_END logged, Discord summary,
            AC API end
OT        → explicit; matches end at a tie with prompt; captain restarts via
            .ktpOT / .draftOT (ktp_ot_timelimit rounds — default 10 min since
            0.10.161, ruleset §1.10 — side swap, separate tech budget)
```

| Type        | Command      | Password | Season-gated | Ready quorum | Duration | Map config            |
|-------------|--------------|----------|--------------|--------------|----------|-----------------------|
| Competitive | `.ktp`       | Required | Yes          | 6            | Map cfg  | `mapname.cfg`         |
| Draft       | `.draft`     | No       | No           | 5            | 15 min   | `mapname.cfg`         |
| 12-Man      | `.12man`     | No       | No           | 5            | 20 or 15 min (menu) | `mapname_12man.cfg` |
| Scrim       | `.scrim`     | No       | No           | 5            | 20 or 15 min (menu) | `mapname_scrim.cfg` |
| KTP OT      | `.ktpOT`     | Required | No           | 6            | `ktp_ot_timelimit` (default 10 min) | `mapname.cfg`         |
| Draft OT    | `.draftOT`   | No       | No           | 5            | `ktp_ot_timelimit` (default 10 min) | `mapname.cfg`         |

The ready quorum is fixed per type in `get_required_ready_count()` (6 for the two password-protected official types, 5 for everything else); it is not a cvar. The map config is whatever `ktp_maps.ini` maps the current map to; 12-man and scrim first try a `_12man` / `_scrim` variant of that file and fall back to the base config when it does not exist. Draft halves are forced to 15 minutes after the config runs.

`ktp_ot_timelimit` (0.10.161) is read live each OT round, not cached. Set it at **server-config level only**: the round announce renders just before the per-map config executes while the clock is set after, so a per-map override makes chat and the actual clock disagree.

12-Man supports a "1.3 Community Discord" branch — captain enters a Queue ID twice for confirmation; match_id becomes `1.3-{queueId}-{shortHostname}`. While the prompt is open every chat line from the captain is captured, so the prompt refuses anything starting with `.` or `/` (0.10.180) and every bare command word the plugin registers (0.10.184): a mistyped `.confirm` once became the queue id, and a match id that matches no fixture makes the stats daemon reject every capture line of the match.

Auto-DC countdown (v0.10.53+) only fires for `.ktp`/`.ktpOT`/`.draft`/`.draftOT`, 30s, cancel via `.nodc`. Since 0.10.167 `client_disconnected` reads the engine's drop reason and classifies it (`kicked`, `banned`, `quit`, `timeout`, `dropped`, `unknown`); since 0.10.168 a kick or ban does not arm the countdown, because the team did not abandon anything and should not have its tech budget charged for an admin action. The skip is logged (`AUTO_TECH_PAUSE_SKIPPED`) and announced in game.

Admin recovery (both ADMIN_RCON, both require the command twice within 10 seconds): `.forcereset` clears all match state; `.restarthalf` restarts the second half at 0-0 keeping first-half scores, and goes live through the same round-live path as a normal half start (0.10.177). Only `.cancel` and `/cancel` cancel a match; the bare chat word `cancel` was unregistered in 0.10.178 after a stray chat line cancelled a 12-man. `.cancel` is refused once a match is live, and an official match cannot be cancelled after its first half; those cases need `.forcereset`.

**Blocked-client ready gate (0.10.172, needs KTPCvarChecker 7.41+).** When the checker reports that a player on a team is blocking cvar corrections (typically `cl_filterstuffcmd 1`), `.ready` is refused with a chat line naming the cvar and the fix; the player is not kicked. Go-live is also held at the moment the last `.ready` lands while any blocked player is on a team, whether or not that player readied, and while held any ready player's `.ready` re-checks, so the match starts once the player fixes the setting, spectates or leaves. `ktp_blocked_cvar_match_types` is a bitmask of `1 << MatchType` (default `61`, every type except scrim; `0` disables). Nothing is checked once a match is live. `CVAR_BLOCK_BRIDGE available=<0|1>` is logged once per map, so a server where the gate is inert says so.

**Shot-detail gate (0.10.171).** `ktp_shot_detail_types`, another `1 << MatchType` bitmask, raises the stats plugin's `ktp_stats_shot_detail` cvar for the life of a match of a listed type. It lives here because DODX exposes a match id but no match type. Raised at round-live, forced back to 0 in the teardown notifier and at `plugin_init`.

</details>

<details>
<summary><b>Inside the state machine: go-live phases and the changelevel trick</b></summary>

State is a set of parallel flags (`g_preStartPending`, `g_matchPending`, `g_matchLive`, `g_currentHalf`, `g_secondHalfPending`, `g_inOvertime`/`g_otRound`, `g_isPaused`, ...) rather than one enum — worth knowing before reading the source.

**Go-live is a staged pipeline, not one function.** When the ready quorum lands, work is split across frames so the player whose `.ready` packet triggered it never eats the cost inside their command dispatch:

| Stage | When | Does |
|-------|------|------|
| Phase 0 | same frame | State flip (`pending → live`), half determination (new match vs 2nd-half vs OT round), match-id mint, tech-budget seeding (half 1 only), stale save-slot clear, staging of any 2nd-half/OT scoreboard restore |
| Phase 0.5 | +0.05s | Map config exec (`ktp_maps.ini` lookup), per-type `mp_timelimit`, then `mp_clan_restartround 1` + `server_exec()` |
| Phase 1 | +0.1s | `dodx_flush_all_stats()` (warmup stats, no match id) → `dodx_reset_all_stats()` → stats paused; arms the wait for round-live (`ktp_await_initial_roundlive`) with a fallback timer sized from `mp_clan_timer` (see Round-state filtering below; a fixed 5s until 0.10.175, which always fired before the 10s clan restart finished) |
| Phase 2 | +0.2s | Roster snapshot (side taken from `team1_current_side()`, spectators excluded), hostname update, Discord embed, `ktp_match_side_map` then `ktp_match_start` forwards, anti-cheat match announce and go-live roster report, 2nd-half context save |
| Round-live event | when the restart completes | Stats unpaused, match id set in DODX, **per-player deaths baseline** (`dodx_set_user_deaths(id, 0)` — zeroes both death counters at the true start-of-play instant), shot-detail cvar raised for listed match types, `KTP_MATCH_START` logged for HLStatsX. Since 0.10.185 that line and `KTP_HALF_END` end with `(event_epoch "<unix time>")`, the game server's own clock read before stats activation, so the daemon can place the boundary when it happened rather than when it read the line |

The baseline placement is the subtle part: `dodx_reset_all_stats` runs about a second before the clan restart actually executes, and a death inside that window (or warmup deaths still in pdata) would skew the score-persistence validation gate for the entire match. Anchoring the baseline to the round-live event closes the window by construction.

**Halves end via intercepted changelevels.** When `mp_timelimit` expires, the game DLL initiates a changelevel — and MatchHandler's `PF_changelevel_I` / `Host_Changelevel_f` hooks are where halves actually end:

- **End of half 1:** save scores, fire `ktp_half_end`, log `KTP_HALF_END`, persist everything to localinfo — then **rewrite the changelevel's destination argument back to the same map** via `SetHookChainArg`. The map reloads, plugins re-init, localinfo survives, and the match re-enters PENDING for the second half with sides swapped.
- **End of half 2 / OT round:** compute the side-swap-aware final score, run the teardown notifier, fire `ktp_match_end` — or, for a tied OT round, redirect to the same map again for the next round.

This is why localinfo is the persistence medium (next section): the engine tears down the whole Pawn world between halves, on purpose, and the match has to survive it.

**One teardown path for every exit (0.10.146).** A match can end ~10 ways — regulation end, decisive OT, OT round limit, `.cancel` variants, `.forcereset`, several abandonment detectors, a map-load restore of a dead match. Each historically closed *some* of the sinks. They now all route through one notifier whose internal order is load-bearing: final stats flush → `KTP_MATCH_END` log (unconditional — HLStatsX closure must not depend on the stats module) → anti-cheat match-end notification (**before** the context clear, because that call drains a final event batch that still reads the match id) → match-context clear. Match-scoped state added since follows the same rule instead of being reset per exit: the notifier also clears a between-rounds stats pause and forces the shot-detail cvar to 0, and the announce-retry budget is dropped in `clear_match_id`, which every teardown exit already reaches.

**Closes with no result (0.10.188).** A second-half `.cancel` and a `.forcereset` close the match through the notifier but fire no `ktp_match_end`, because stats consumers and KTPCvarChecker treat that forward as a finished match. They fire `ktp_match_aborted(matchId, map, matchType, reason)` instead (`reason` is `secondhalf_cancel` or `forcereset`), right after the notifier and before the match id is cleared, so the demo recorder can close its window. A pre-start `.cancel` fires nothing: no match window was opened.

</details>

<details>
<summary><b>Localinfo persistence: surviving the map change</b></summary>

Engine localinfo is the only plugin-writable store that survives a changelevel, so match state crosses halves as a set of small keys (each value capped at 127 bytes — which is why rosters are chunked one player per key):

| Key | Carries |
|-----|---------|
| `_ktp_mid` / `_ktp_map` / `_ktp_mtyp` | Match id, map, match type |
| `_ktp_mode` | `""` / `"h2"` / `"ot1"`, `"ot2"`, ... |
| `_ktp_live` | Live flag — how a fresh map load detects an abandoned match |
| `_ktp_state` | Pause counts + **tech budgets** (rewritten on every budget deduction, so a mid-half crash can't refund spent budget) |
| `_ktp_h1` / `_ktp_h2` | Per-half scores (`_ktp_h2` refreshed by a periodic save task) |
| `_ktp_t1n` / `_ktp_t2n` | Team names, keyed by identity (team 1 = started Allies) |
| `_ktp_dmsg` / `_ktp_dch` | Discord message + channel id — the match embed is edited in place across halves |
| `_ktp_caps` | Captains (name + SteamID, sanitized) |
| `_ktp_reg` / `_ktp_ots` / `_ktp_otst` | OT: regulation totals, per-round scores, OT tech budgets + starting side |
| `_ktp_r1_<i>` / `_ktp_r2_<i>` | Chunked rosters, one `"name|sid"` per key |

Mid-match disconnect/rejoin score persistence is deliberately **not** in localinfo — it's an in-memory, SteamID-keyed slot table, because it only needs to survive a player's absence, not a map change. The save path runs the validation gate described in Layer 5; restore triggers on the rejoining player's team pick (not putinserver — the player has no team yet), writes frags/deaths/score back, broadcasts the scoreboard, and burns the slot (one-shot). After any restore, the observed-deaths counter is resynced to pdata so the two mechanisms re-converge.

</details>

<details>
<summary><b>Tech-only pause + real-time HUD</b></summary>

Tactical pause (`.pause`/`.tac`) has been disabled since v0.10.35 — only `.tech` is allowed. Each team gets one budget (default 300s, `ktp_tech_budget_seconds`) **per match, not per half** — it's seeded once at match start, carried across the halftime side swap, and persisted to localinfo on every deduction. A team that spends four minutes in the first half starts the second with one. Overtime seeds its own separate budget.

```
Player .tech → 5s countdown → ktp_silent_pause 1 → rh_set_server_pause(true)
                                          ↓                 [game freezes]
ReHLDS fires SV_UpdatePausedHUD every frame → ReAPI forward →
                                          ↓
KTPMatchHandler renders (throttled to 1/sec):
  == GAME PAUSED ==     Type: TECHNICAL    By: <player>
  Elapsed: M:SS  |  Remaining: M:SS
  .resume  |  .go
```

Mechanics worth knowing:

- **The paused-HUD hook is the plugin's clock.** AMXX tasks don't tick while the server is paused (game time is frozen), so everything time-based during a pause — the unpause countdown, budget warnings, auto-confirm — runs inside the per-frame `RH_SV_UpdatePausedHUD` handler, self-throttled against wall-clock time.
- **Budget accounting** uses wall-clock: the timer starts *before* the 5s pre-pause countdown (charged to the pausing team, deliberately), and the elapsed time is deducted when the unpause countdown completes — clamped, clock-skew-guarded, and written to localinfo immediately.
- **Resume is two-party:** the pausing team `.resume`s, the other team confirms with `.go` (or a 60s auto-confirm fires), then a 5s countdown ends with `rh_set_server_pause(false)`.
- **Intermission refuses a pause (0.10.165).** `execute_pause()` refuses during intermission and both the `.tech` pre-pause countdown and the auto-DC countdown abort there; a `.tech` typed seconds before timelimit used to run its countdown into the map change and freeze the server inside it. `g_isPaused` is also cleared at `plugin_init`, since the engine unpauses on every map load but the Pawn global outlived it.
- **`ktp_lan_mode 1`** (read live, never cached) makes tech pauses indefinite and uncharged for LAN events.
- **HUD recipients (0.10.179).** The pre-start, ready-up and 2nd-half/OT pending HUDs go to connected humans only (`get_players(..., "ch")`), because the HLTV proxy is a client and was recording the lobby text into every demo. The pause HUD still broadcasts to the proxy on purpose: the caster overlay feed carries no pause countdown.

Pause chat relay merged into `cmd_say_hook` since v0.10.111 — KTPAMXX command-registration dedup blocks the same plugin from registering two handlers for `say`, so the previous separate `handle_pause_chat_relay` was being silently dropped.

</details>

<details>
<summary><b>Performance & extension-mode quirks</b></summary>

Match start, ready-up, halftime, and the say-hook are all deferred or fast-pathed to keep heavy work out of the per-packet `clc_stringcmd` dispatch:

| Path | Technique | Frame impact |
|------|-----------|--------------|
| Match start | 3-phase deferred work (state → stats → Discord) + 50ms map-cfg exec defer (0.10.113) | ~160ms → low single digits |
| `.confirm` → pending | Deferred to next frame | ~15-20ms saved |
| Say hook | Non-command chat returns after 4-byte prefix check | ~99% of chat skips parsing |
| Periodic score save | 120s interval, skip I/O when scores unchanged | Eliminated 5.1ms inter-frame gaps |
| `cmd_ready` (will_start=0) | Split into 5 profiled helpers in 0.10.114; spikes vanished post-JIT 2026-04-25 | ~163ms → undetectable |

**Score tracking quirk (0.10.110):** in extension mode `dod_get_team_score()` returns 0 — DODX's `Client_TeamScore` message handler never receives messages because dispatch doesn't reach C++ handlers. `dodx_get_team_score()` reads gamerules memory directly and is always live.

**Round-state filtering (0.10.101):** three-layer defense against phantom kills during round-freeze — `dodx_set_stats_paused()` halts C++ accumulation, `KTP_ROUND_FREEZE`/`KTP_ROUND_LIVE` log events guard HLStatsX, and go-live is event-driven rather than timed. As of 0.10.176 the match goes live on the real `RoundState=1` (hooked with `register_event`, which extension mode dispatches; `register_message` never ran there), about 5s after the clan restart's reset, and `KTP_MATCH_START` is logged then. A `RoundState=1` from the warmup round, before that reset, is ignored. The fallback timer for a signal that never comes is `mp_clan_timer` + 3s, re-armed from the config task, then 15s from the reset once it is seen. Between rounds DODX stats stay paused for the freeze, released by `RoundState=1` or a 30s watchdog.

**Anti-cheat integration points (as the plugin source shows them).** All of them use the `ac.ini` `api_base_url` / `server_secret` transport, are silent no-ops when `ac.ini` is absent, and are suppressed for a `.testmatch`.

- **Match announce / end** (`send_ac_match_announce`, `send_ac_match_end`): link the match id to the server for the backend. The announce carries `matchType` since 0.10.170. Since 0.10.174 it reports through its own callback (`AC_ANNOUNCE_OK` / `AC_ANNOUNCE_FAILED` with match id, endpoint and attempt) and an unconfirmed announce is re-sent on the 30s weapon-timeline flush until a 2xx latches it, the match id changes, or `AC_ANNOUNCE_MAX_ATTEMPTS` is spent (`AC_ANNOUNCE_GIVEUP`). The route is an idempotent upsert, so a duplicate is harmless.
- **Telemetry batches** (`send_ac_weapon_timeline_batch`, `send_ac_aim_geometry_batch`, `send_ac_weapon_fire_batch`): drained every `WEAPON_FLUSH_INTERVAL`. The fire and aim flushes walk player slots from a rotating start cursor for truncation fairness; the start slot is read once before the loop (0.10.173 — deriving each step from a cursor that also advanced sent some players twice and skipped others, with clean loss counters). `AC_WEAPON_FIRE_ACCOUNTING_MISMATCH` logs if emitted plus truncated shots ever differ from the buffered count.
- **Go-live roster report** (`send_ac_roster_report`, 0.10.181; id-scoped since 0.10.182): Phase 2 posts the SteamIDs of the players on teams and prints who has a live client session. The reply is believed only if it carries one row per id sent, each echoing the exact bytes sent, with a readable liveness field on every row; anything else fails open to one chat line saying the reading was unavailable, plus a log event, rather than a count. Public chat names who is live, never who is not, and each list is capped at `AC_ROSTER_MAX_LINES` because `client_print(0, ...)` is one reliable message per client per line and an overflow drops the player. Connected `ADMIN_RCON` holders additionally get a private not-live list (0.10.186). A slot's authid is re-read before anyone is named, since slots recycle across the async boundary. `AC_ROSTER_*` events go to the AMXX log only; nothing downstream parses them.
- **Auto-start arm and ready-up nudge** (`ac_arm_*`, `ac_nudge_*`, 0.10.187): for `.ktp` and `.ktpOT` only, the plugin posts the on-team SteamIDs with a phase (`prestart`, `pending`, `live`) and a per-episode nonce from the password accept onward, every `AC_ARM_INTERVAL` seconds and on roster changes, so a signed-in client can start its own session. During an official pending phase, a player the backend reports without a session gets one private chat line, once per phase. Types that take no password never arm.

`log_ktp` formats into a 512-cell static buffer (0.10.184; at 256 several lines lost their tails), and a source test renders every `log_ktp` call at its worst case against that size.

**Notable historical fixes (newest first):**
- 0.10.188 — `ktp_match_aborted` forward for second-half `.cancel` and `.forcereset`; `ktp_matchhandler.inc` declares every forward so a consumer's signature drift is a compile error
- 0.10.185 — `KTP_MATCH_START` / `KTP_HALF_END` carry `event_epoch`, the producer's clock, so an ingest backlog can no longer put a half's first events before its recorded start
- 0.10.181-0.10.187 — Go-live anti-cheat roster report, admin-only detail, auto-start arm and private ready-up nudge (see above)
- 0.10.180/0.10.184 — The 1.3 Queue ID prompt refuses chat commands and bare command words
- 0.10.179 — Pre-match HUDs sent to humans only so they are not recorded into HLTV demos
- 0.10.178 — Bare chat word `cancel` unregistered as a match command
- 0.10.175-0.10.177 — Go-live moved to the real `RoundState=1`: the handler had been hooked with `register_message` and never ran in extension mode, so a fixed 5s fallback took every match live about 5s before the round started and warmup kills counted as match stats. `.restarthalf` put on the same path
- 0.10.174 — Anti-cheat match announce retried and logged with its match id
- 0.10.173 — Weapon-fire flush rotation bug: some players' shots sent twice, others never
- 0.10.172 — Blocked-client `.ready` refusal and go-live hold (with KTPCvarChecker 7.41)
- 0.10.171 — `ktp_shot_detail_types` match-type gate for shot-registration diagnostics
- 0.10.167/0.10.168 — Dead overtime-break subsystem removed (`.otbreak`/`.skip` now answer "not supported"); disconnect reasons classified; kicks and bans exempt from the auto tech-pause
- 0.10.162-0.10.166 — Overtime attribution and reporting: the OT roster snapshot had filed players by a hardcoded second-half swap rather than the side each team actually started on, and OT Discord output reported from the same wrong side. `.forcereset` followed by a fresh start is the trigger that reaches regulation play too
- 0.10.161 — OT half length becomes `ktp_ot_timelimit` (default 10 min, was a hardcoded 5; ruleset §1.10), read live each OT round
- 0.10.156-0.10.160 — Match-telemetry upload hardening: aim-geometry and weapon-fire batches drain to the backend on a fixed interval, rows carry roster identity rather than slot numbers, truncation under load is rotation-fair and counted, and a shot outside a match never borrows a match id. 0.10.158 also fixed the game server emitting every `weaponstats` log line twice — duplicate rows had been flowing into HLStatsX accuracy stats
- 0.10.157 — `abandoned_pending` teardown left in-memory half state behind, so a later half could run with an empty match id (the parser-corrupting shape HLStatsX had been seeing); the empty-match-id refusal now covers the path that actually leaks
- 0.10.151-0.10.154 — The OT correctness cluster: three coupled bugs reachable in every multi-round overtime, fixed together after review caught a regression in the first attempt; 0.10.152 also stopped abandoned matches leaving the engine-persistent `ktp_match_competitive` cvar set
- 0.10.147-0.10.150 — Pre-start `.confirm` HUD shows current names (plugin half of the .929 rename fix); non-live tech time never charged; a spectating RCON admin can `.resume` a non-live pause; `.setstate` made reachable from the Tier-2 harness (chat-only commands are otherwise untestable — DoD ships no bots)
- 0.10.146 — All ~10 match-teardown exits (`.cancel` branches, `.forcereset`, abandonment, changelevel paths) now route through one idempotent teardown notifier, so every exit closes every sink (Discord, HLStatsX `KTP_MATCH_END`, backend match row). Also: only the initiating team can `.cancel` a live OT, and OT ends now emit `KTP_MATCH_END`
- 0.10.144 — Score-persistence validation gate tuned: tolerates the benign one-death divergence between the two independent death counters while still refusing anything that looks like a struct shift. Score persistence declared live in production 2026-07-13
- 0.10.142 — Two long-standing criticals: explicit-OT state was re-initialized on every all-ready (clobbering round/scores mid-OT), and a never-reset changelevel debounce latch disabled the primary match-end path for the process lifetime
- 0.10.141/0.10.143 — Score-persistence plugin half: slot bookkeeping, go-live death baselines, team-pick resync, one-shot restore rows
- 0.10.115 — Anti-cheat match linkage (match start/end announce) — silent no-op when `ac.ini` absent
- 0.10.111 — Pause chat relay restoration after KTPAMXX 2.7.3 dedup
- 0.10.103 — Timelimit during ready-up triggered blocked changelevel storm (NY1 incident: 5.4 GB logs at 2000 lines/sec)
- 0.10.82 — `pfnChangeLevel` debounce: 26M+ calls reduced to 1 per intermission
- 0.10.34 — OT recursive loop crash from hook re-entry during round transitions

</details>

---

#### KTPCvarChecker

**Repository:** [github.com/afraznein/KTPCvarChecker](https://github.com/afraznein/KTPCvarChecker) — **Version:** see the fleet version table — **License:** GPL v2 — **Plugin file:** `ktp_cvar.amxx`

Real-time client cvar enforcement. Pure auto-correction + logging — no kicks or bans. Built on KTPAMXX's `client_cvar_changed` forward (which surfaces ReHLDS's `pfnClientCvarChanged` callback to plugins). Flags violations to Discord in batches per player. Since 7.29 it also tracks clients that stop answering cvar queries entirely (a silent client can't be validated), alerting admins without taking action against the player. Since 7.41 it reports clients that are blocking corrections to KTPMatchHandler, which refuses `.ready` on them; the checker itself still never kicks. Since 7.33 it also carries a log-only netcode observation layer that enforces nothing.

<details>
<summary><b>Detection pipeline</b></summary>

```
KTPCvarChecker queries cvars  →  Game client responds  →  ReHLDS pfnClientCvarChanged
   Priority tier: rotation, one         →  KTPAMXX client_cvar_changed forward
                  query per 0.3s tick   →  Trie lookup (O(1)) → validate → defer
   Standard tier: rotation, one            enforcement → batch Discord embed
                  query per 1.0s tick
   Initial scan:  full set at connect
```

Both tiers rotate — one query per task tick per player, because the engine only processes about one cvar-query callback per frame anyway. Worst-case detection latency is therefore `tier size × tick interval`; the tier sizes are compile-time facts (`PRIORITY_CVARS_COUNT`, `TOTAL_CVARS` in `ktp_cvar.sma`) rather than numbers this document tries to keep current. Since 7.32 the standard tier is **derived** at init as the full set minus the priority set — it used to be a second hand-typed list that every add/remove/re-tier had to be replayed into, with nothing checking the two agreed (and an init-time tripwire now logs if a priority name matches nothing in the full set).

Every entry in `gs_cvars` must be a cvar the DoD client actually registers. A query for one it lacks answers `Bad CVAR request`, which parses to `0.0` and silently passes any rule of `0`; 7.40 removed five entries that had enforced nothing for that reason.

**Corrections send the bound's own table string (7.38).** The write-back is `client_cmd(id, "%s %s", name, required)`, where `required` is the string from `gs_calvalues` / `gs_altvalues`. It used to format the float with `%.3f`, and AMXX's formatter truncates instead of rounding, so `0.01` (float32 `0.0099999998`) was sent as `0.009`, failed its own bound on the next query, and after three attempts the player was reported as blocking enforcement. The result also depended on the FPU mode the core was built for. Never reintroduce a float format on this path.

Trie lookup (v7.21) replaced a linear `equal()` scan over the whole cvar list that ran on every callback. Together with the v7.19 deferred enforcement queue (per-cvar bitmask, processed on next frame via `set_task(0.0)`), this resolved the 160-185ms frame freezes seen Feb 2026 when enforcement ran inside the opcode handler.

</details>

<details>
<summary><b>Monitored cvars + special cases</b></summary>

**Priority tier** (netcode/aim cvars plus, since 7.27, the high-value visual cvars — `r_fullbright`, `r_lightmap`, `gl_picmip` and relatives):

| Cvar | Rule | Notes |
|------|------|-------|
| `m_pitch` | Exact `0.022` or `-0.022` | Inverted mouse allowed |
| `cl_pitchdown` / `cl_pitchup` | Exact `89` | |
| `cl_updaterate` | Range `100-120` | Ceiling matches `sv_maxupdaterate 120` in the shipped server config; stock clients are reported to cap near 102 on the receive side (closed-source client, not verified here) |
| `cl_cmdrate` | Range `500-1000` | Floor raised from 100 in 7.54; ceiling raised from 500 in 7.25 |
| `rate` | Exact `100000` | Locked (was a range, narrowed in 7.22) |
| `ex_interp` | Range `0.01-0.05` | Floor is one packet interval at the `cl_updaterate` floor; ceiling accommodates SA/EU 140-160ms ping. A sub-floor value is corrected but never escalates to a block (7.42) |

(`cl_lc` / `cl_lw` were enforced here until 7.25 — client-side lag-comp/weapon-prediction toggles turned out to be pure self-handicaps. The same no-competitive-surface reasoning removed `cl_smoothtime` in 7.22 and `cl_mousegrab` in 7.30.)

**Standard tier** (everything else, rotated): graphics (`gl_*`, `texgamma`, `lightgamma`), audio (`s_show`), movement (`m_side`, `cl_pitchspeed`/`cl_yawspeed`/`cl_anglespeedkey`), gameplay (`fps_max`, `hud_takesshots`). The authoritative list is `gs_cvars[]` in `ktp_cvar.sma`.

**Dynamic enforcement:** `hud_takesshots` only enforced during competitive matches (gated by KTPMatchHandler's `ktp_match_competitive` cvar — pointer cached, lazy re-cache if MatchHandler loads after CvarChecker).

**`cl_filterstuffcmd 1` detection and the blocked state:** clients with the filter on silently drop enforcement commands. After `MAX_ENFORCE_ATTEMPTS` (3) failed corrections for the same cvar the player is marked blocked for that cvar, told what to type (`cl_filterstuffcmd 0; <cvar> <value>`), and the plugin stops re-sending the correction (`FILTERSTUFF_BLOCKED` in the log, player value printed with `%.6f` so the deciding digit is visible). Clean clients self-heal silently within 2s. The block clears on that cvar's next in-range answer or on a real disconnect.

**Blocked bridge to KTPMatchHandler (7.41).** `plugin_natives` registers the `ktp_cvar_checker` library and `ktp_cvar_get_blocked(id, cvar[], cvarLen, required[], requiredLen)`, which returns how many enforced cvars the player is blocking and fills in the first one's name and required value. KTPMatchHandler 0.10.172+ refuses `.ready` and holds go-live on it; which match types refuse is the match handler's setting (`ktp_blocked_cvar_match_types`), not this plugin's. Details that matter:

- Blocks survive a map change for the same player. `client_disconnected` reads `drop`: false means a map change, so the blocked cvars are kept along with the authid, and `client_putinserver` restores them only for that authid. A real drop or a different player clears everything. Shared authids (`STEAM_ID_LAN`, `VALVE_ID_LAN`, `STEAM_ID_PENDING`) never carry.
- `hud_takesshots` is reported only while it is enforced: `fn_takesshots_exempt()` is the one gate shared by enforcement and the native.
- A sub-floor `ex_interp` never sets the blocked flag (7.42). Corrections stop after the third attempt and the case logs `INTERP_UNCORRECTED` instead. `0.009` was the floor until 7.38, so a long-legal value would otherwise have stopped matches from starting. Above the ceiling still blocks.
- A wrong block now keeps a player out of matches, so before staging a table change check fleet logs for `FILTERSTUFF_BLOCKED` or `INTERP_UNCORRECTED` spread across many players on one cvar. The match-side kill switch is `ktp_blocked_cvar_match_types 0`.

**Netcode observation (7.33+, log-only).** None of this corrects anything or affects `.ready`:

- `cl_lc` / `cl_lw`, `rate` and `cl_updaterate` are sampled from userinfo and transitions logged (`LAGCOMP_CHANGED`, `NETOBS_CHANGED`). `client_infochanged` itself performs **zero** userinfo reads (7.36): it sets a per-player dirty flag that the priority rotation task consumes. The core runs that forward while holding a pointer to the player's name in the engine's four-slot rotating info-value buffer, and extra reads inside the forward recycled the slot and corrupted the AMXX name cache. The carrier is a flag on an already-running task rather than a one-shot `set_task`, because extension mode clears the task manager mid-activation.
- `NETOBS_INTERP_LOW` / `NETOBS_INTERP_OK` (7.35) compare `ex_interp` against one packet interval, using the interval the engine will actually serve after its `sv_minupdaterate` / `sv_maxupdaterate` clamp (7.37).
- Observe-only cvars (`gs_observe_cvars`) are queried once at settle and logged as `NETOBS_CVAR`. They are held outside `gs_cvars` on purpose, because every name in that array is corrected to a value.
- `NETOBS_SNAPSHOT` (7.43) logs the five rotation-polled net cvars plus the lag-comp flags per player: when first complete, on change, and at match start / half end / match end with the match id and half. Those boundaries come from KTPMatchHandler's forwards and also issue the engine's `ktp_net_flush <match> <half>` command, so the engine's per-client `net_client:` slice and the client's declared settings share a label. While a half is live a repeating task flushes every `NETFLUSH_MINUTE_SECS` (10s since 7.45, matching the engine's server-wide window); the pre-live flush is labelled `prelive`.

**Source-invariant gates.** Plugin logic cannot run outside a live AMXX server, so the repo's `Source Invariants` workflow runs Python checks under `tools/` that read the tables and branches out of `ktp_cvar.sma`: table lengths and index defines (`check_cvar_tables.py`), every bound round-tripped through a model of the AMXX formatter on both FPU modes (`check_enforce_roundtrip.py`), the interp pairing arithmetic (`check_interp_pairing.py`), and the blocked-bridge shape (`check_blocked_bridge.py`). Each rule carries a mutation control that must fail. `check_published_cvars.py` (its own workflow) compares `gs_cvars` against the public cvar list in `KTP_Documentation` in both directions, so adding or removing an enforced cvar needs the published list changed too.

**Notable historical fixes:**
- 7.46 — `cl_upspeed` added to the observe-only tier; nothing enforced
- 7.43-7.45 — `NETOBS_SNAPSHOT` and `ktp_net_flush` at match boundaries, then every 60s, then every 10s while a half is live
- 7.42 — Sub-floor `ex_interp` corrected but never blocked
- 7.41 — `ktp_cvar_get_blocked` native; blocks carried across map changes for the same SteamID
- 7.40 — Five enforced cvars the DoD client does not register removed; BLOCKED lines print the player value with `%.6f` instead of hiding the deciding digit
- 7.39 — `cl_bob` ceiling lowered to the published value
- 7.38 — Write-back sends the bound's table string; `ex_interp` floor `0.009` → `0.01`
- 7.36 — Zero userinfo reads inside `client_infochanged` (AMXX name-cache corruption)
- 7.33-7.37 — Log-only netcode observation: lag-comp flags, `rate` / `cl_updaterate`, the `ex_interp` pairing check, observe-only cvars
- 7.32 — Standard tier derived at init from the full set minus the priority set, replacing a second hand-typed list nothing kept in sync; a priority name matching nothing in the full set now logs a tier-mismatch at startup instead of silently dropping the cvar
- 7.31 — Discord violation-batching correctness pass (no cvar-tier or enforcement changes)
- 7.30 — `cl_mousegrab` removed from enforcement. It's a client-only SDL pointer-grab setting with no gameplay surface, and enforcing it penalized windowed/multi-monitor players for no competitive benefit
- 7.29 — Silent-client tripwire: a client that hasn't answered any cvar query for well past the engine's own timeout gets flagged to admins (alert-only, with a join grace period)
- 7.27 — Visual cvars promoted to a faster detection tier and the connect-scan window tightened; Discord batching keyed by SteamID
- 7.22 — `lightgamma` floor adjusted from `1.81` to `1.809` (IEEE 754: `1.81` stores as `1.80999994`, engine reports `1.809`); `cl_smoothtime` enforcement removed (cosmetic, no competitive advantage)
- 7.20 — Discord task leak (no task ID) caused doubled notifications on player-slot interleave
- 7.19 — Deferred enforcement queue (per-cvar bitmask) replaces single-slot defer that lost concurrent violations

</details>

---

#### KTPFileChecker

**Repository:** private — **Plugin file:** `ktp_file.amxx`

File consistency validation: at client connect it checks player models, sounds and weapon models against the server's copies, so modified files are noticed. It is **audit-only by policy** (formalized 2026-07): the plugin never kicks. It records and reports to admins through per-player Discord embeds, and enforcement decisions stay with human admins. Because the repository is private, its configuration and internals are documented there rather than here.

---

#### KTPAdminAudit

**Repository:** [github.com/afraznein/KTPAdminAudit](https://github.com/afraznein/KTPAdminAudit) — **Version:** see the fleet version table — **License:** MIT

Menu-based kick / ban / changemap / restart / quit. All actions Discord-audited. Ties together a few ReHLDS hooks: `RH_SV_Rcon` (RCON command audit), `RH_ExecuteServerStringCmd` (catches LinuxGSM and console-source commands), and `RH_Host_Changelevel_f` (changemap interception).

Since 2.7.17, timed bans persist across restarts (`configs/ktp_timed_bans.ini`, re-applied at boot with remaining time rounded up), `.unban <steamid>` removes one, and the plugin consumes ReHLDS .928's failed-RCON audit events — failed attempts are batched per source into a single Discord summary rather than one embed per attempt.

**Central ban list (2.7.20).** Fleet SteamID bans previously lived only in each instance's engine ban list, applied by hand per server. The backend now renders the active list to a distributed config file, and this plugin applies it on every instance. Design points that matter: the engine *owns* `banned.cfg` (it rewrites it via `writeid`), so distributing that file would fight the engine's own writes and silently resurrect lifted bans — only a game-side actor calling `removeid` makes an unban actually propagate. The plugin removes only entries it applied (an admin's in-game ban is never lifted by a list refresh), refuses a truncated list via an end-marker/row-count check (applying a fragment would silently unban everyone past the cut — the one failure that looks exactly like success), and the list carries absolute unban epochs rather than durations, because a stored duration expires differently on every instance depending on when it last booted.

<details>
<summary><b>Commands & permissions</b></summary>

| Command | Flag | Notes |
|---------|------|-------|
| `.kick` | `c` ADMIN_KICK | Menu-based player select; immune players (`a`) hidden from target list |
| `.ban` | `d` ADMIN_BAN | Duration menu: 1h / 1d / 1w / permanent; SteamID argument strictly shape-validated |
| `.unban` | `d` ADMIN_BAN | Remove a timed ban by SteamID (2.7.17) |
| `.changemap` | none | Available to all players; **blocked during active matches** (uses `ktp_is_match_active()`); 5s countdown |
| `.restart` / `.quit` | `l` ADMIN_RCON | Server control (RCON `quit`/`exit` blocked at engine level — must use `.quit` in-game since 2.7.1) |

Player drops use `ktp_drop_client` (KTPAMXX native) instead of `kick` — KTP-ReHLDS blocks the `kick` console command outright to prevent untraceable RCON/HLSW kicks. `ktp_drop_client` calls ReHLDS's `DropClient` API directly, keeping the audit trail intact.

HLTV proxies appear in the kick menu (since 2.3) so admins can drop a misbehaving HLTV without console gymnastics.

</details>

<details>
<summary><b>Notable historical fixes</b></summary>

- 2.7.15 — Immunity re-checked at ban execution time (not just menu time); audit lines added on all cancel paths
- 2.7.14 — Removed a synchronous `server_exec()` from the `.changemap` countdown that corrupted the destination map's task scheduler, silently killing every `set_task` on the new map (contributed fix)
- 2.7.12 — Changelevel hook was returning `HC_SUPERCEDE` for ANY pending changelevel during the countdown lock, including KTPMatchHandler's match-end map change. Now allows changelevel if the requested map matches `g_pendingChangeMap`. Also: ban duration menu read target name without re-checking `is_user_connected`, so a disconnect mid-menu showed whoever now occupied the slot.
- 2.7.11 — Slot-recycling TOCTOU on kick/ban: between menu pick and action execution a slot could host a different player. Now stores SteamID at selection time and re-validates before action. `STEAM_ID_PENDING`/LAN/BOT bans now warn + fall back to kick instead of silently failing.
- 2.7.7 — Intermittent (~10%) changemap countdown failure: `set_task()` from inside the changelevel hookchain handler intermittently failed to register. Fixed by calling `start_changelevel_countdown()` directly without hook routing.
- 2.7.6 — Countdown's `server_cmd("changelevel")` had no `server_exec()`, so the command sat in the buffer forever (Chicago 2 incident, three failed `.changemap` attempts requiring `.quit` to recover).
- 2.7.4 — `g_changeMapInProgress` lock could get permanently stuck on plugin reload mid-countdown, blocking ALL future changelevels including mapcycle rotation (NY 27015: 3+ hours of 160ms phys spikes from the engine retrying blocked changelevels in the physics loop).

</details>

---

#### KTPPracticeMode

**Repository:** [github.com/afraznein/KTPPracticeMode](https://github.com/afraznein/KTPPracticeMode) — **Version:** see the fleet version table — **License:** GPL v2

Practice mode for warm-up and aim drills. Infinite grenades, spawn-grenade for grenade-less classes, noclip, extended timelimit, and HUD indicator. Auto-exits when the server empties or a match starts (detected via `ktp_is_match_active()` at pre-start phase). Since 1.4.6 the KTPMatchHandler dependency is genuinely optional (native calls are filtered when it's absent).

<details>
<summary><b>Commands & behavior</b></summary>

| Command | Notes |
|---------|-------|
| `.practice` / `.prac` | Enter — anyone, when no match is active. Sets `mp_timelimit 99` + `sv_cheats 1`, appends ` - PRACTICE` to hostname, starts HUD + reminder tasks |
| `.endpractice` / `.endprac` | Manual exit; restores cvars, hostname, and disables noclip on all players |
| `.noclip` / `.nc` | Toggle (practice-only) |
| `.grenade` / `.nade` | Spawn a team-appropriate grenade — Allies hand grenade, Axis stick, British Mills bomb |

Auto-exit triggers: server empties (5s polling, excludes bots + HLTV), or a match enters pre-start. On map change, state persists via `_ktp_prac` localinfo and re-announces on the new map. Commands are registered with the `.` prefix only.

</details>

<details>
<summary><b>Grenade refill mechanics & notable fixes (newest first)</b></summary>

**v1.4.9 (2026-08)** — dropped the manual `AmmoX`. It was only needed because DODX also wrote the client's "last sent" ammo counter, which suppressed the game DLL's own update; DODX 2.7.29 stopped writing it, so the DLL now emits the message for the slot it actually wrote. The hardcoded slot numbers were correct; the defect was two unsynchronised writers of one client counter. Requires DODX 2.7.29 or later, and must never be deployed ahead of it. `.grenade` now reports success on the give and set-ammo returns only.

**v1.4.8 (2026-08)** — `.grenade` reads the three DODX return values before telling the player anything; a failed give used to be announced as a success while the log said otherwise.

**v1.4.7 (2026-08)** — auto-exit on match start no longer misreports itself as "(server empty)"; the two auto-exit paths now carry distinct reasons.

**v1.4.6 (2026-07)** — native filter so KTPMatchHandler is truly optional, noclip flag sweep on exit, alive-gated sweep-all, deferred task stop.

**v1.4.5 (2026-07)** — `.grenade` class-range rule for British grenades, `mp_timelimit` restored symmetrically on map-change exit, hostname boot-race fix.

**v1.4.3 (2026-07-03)** removed an ungated `dod_grenade_explosion` debug log that fired on every grenade explosion in every live match (its comment claimed it was practice-only). Each line did a synchronous file write on the game thread — found sitting on stall frames during the July frame-spike investigation. The refill-result log now fires only on an actual refill failure.

**v1.4.1 (2026-04-20)** added diagnostic logging to both refill paths — entry state (id/wpnid/practice/connected/alive) and per-native return values — to narrow a regression where auto-refill silently stopped working after some map changes.

**v1.4.0 (2026-04-04)** fixed `.grenade` and the `dod_grenade_explosion` auto-refill. Worth understanding because the same DODX pattern applies to KTPGrenadeLoadout: **DoD removes the weapon entity when the last grenade is thrown.** Setting pdata ammo alone creates "invisible" grenades the player can't select. The correct sequence is:

```
dodx_give_grenade(id, type)        → recreates the weapon slot
dodx_set_grenade_ammo(id, type, n) → sets the ammo count
```

The game DLL then sends the `AmmoX` HUD update itself. Until 1.4.9 the plugin followed these with its own `dodx_send_ammox` at a hardcoded ammo slot; see the 1.4.9 note above. Both `.grenade` and the auto-refill handler use this sequence and check both return values. The fix also depended on KTPAMXX 2.7.4's DODX fallback init (SV_ActivateServer hook registered too late, leaving CPlayer array uninitialized on first map).

**v1.3.2 (2026-03-24)** — `client_death` now also calls `dodx_set_user_noclip(0)` instead of just clearing the tracking flag (dead-in-noclip players respawned still flying); hostname restore raised from 0.5s to 1.5s to fire after configs load; British team support added to `.grenade`.

</details>

---

#### KTPGrenadeLoadout

**Repository:** [github.com/afraznein/KTPGrenades](https://github.com/afraznein/KTPGrenades) — **Version:** see the fleet version table — **License:** GPL v2

Per-class grenade count configuration via `<configsdir>/grenade_loadout.ini`. Applied 0.2s after spawn (delay lets the game's default loadout apply first, otherwise it gets overwritten back). Supports classes that don't normally spawn with grenades (sniper, MG, bazooka).

<details>
<summary><b>Configuration & behavior</b></summary>

```ini
[allies]    ; sections are cosmetic — class names are globally unique
garand = 2
sniper  = 1   ; classes without default grenades supported
[axis]
kar     = 2
[british]
enfield = 2
piat    = 0
```

Cvars: `ktp_grenade_loadout` (1=on), `ktp_grenade_loadout_debug` (verbose per-spawn log; off by default — was the source of a 196ms spike on 12-man round starts before being made opt-in).

**Spawn batching (1.0.5):** all spawns in the same frame are processed in a single task instead of per-player `set_task()` — eliminated 12 `log_amx()` calls per round start.

**Grenade refill pattern (1.0.3):** uses the same `dodx_give_grenade` → `dodx_set_grenade_ammo` sequence as KTPPracticeMode (see above) — without `dodx_give_grenade` first, classes without default grenades got ammo set but no weapon slot and couldn't select them. Since 1.0.12 the plugin no longer sends its own `AmmoX` afterwards and its `AMMOSLOT_*` defines are gone (same reasoning and the same DODX 2.7.29 floor as PracticeMode 1.4.9).

**Notable historical fixes:** 1.0.12 dropped the manual `AmmoX` send (the game DLL emits its own once DODX stops suppressing it); 1.0.11 dropped hand-copied grenade weapon-id defines in favour of the `dodconst.inc` enum (a copied literal diverges with no compiler error if the enum ever shifts); 1.0.10 `dodx_set_grenade_ammo()`'s return checked — a failed ammo write used to be followed by a HUD sync advertising grenades the player didn't have; 1.0.9 INI value validation (inline-comment-safe parsing) plus failure logging on the give-grenade path; 1.0.7 INI section parsing removed (sections never enforced — class names globally unique); 1.0.6 INI key copy not clamped to buffer (config keys >31 chars overflowed `key[32]`); 1.0.6 `g_bTaskScheduled` not reset on map change blocked all future spawn processing if a map change happened mid-batch.

</details>

---

#### KTPGrenadeDamage

**Repository:** [github.com/afraznein/KTPGrenades](https://github.com/afraznein/KTPGrenades) — **Version:** see the fleet version table — **License:** GPL v2

Reduces grenade damage by a configurable percentage. Hooks DODX's `dod_damage_pre` forward and returns a modified damage value; DODX heals the victim by the difference.

<details>
<summary><b>Configuration & weapon coverage</b></summary>

| Cvar | Default | Range |
|------|---------|-------|
| `ktp_grenade_dmg` | 1 | 0/1 toggle |
| `ktp_grenade_dmg_reduce` | 50 | 0-100 (percent) |

Cvar is cached at `plugin_cfg` (1.0.4) — was being read with `get_pcvar_float()` on every grenade damage event in a hot path. RCON changes require a map change to take effect (acceptable for a rarely-changed setting).

Covers all grenade weapon IDs: `DODW_HANDGRENADE` (US), `DODW_STICKGRENADE` (German), `DODW_HANDGRENADE_EX`/`DODW_STICKGRENADE_EX` (variants), `DODW_MILLS_BOMB` (British).

**Friendly fire excluded since 1.0.3** — TK damage was incorrectly being reduced; now skipped when the `TA` flag is set on the damage event. Also: setting reduction to 100% used to leave a minimum-1 damage floor; now correctly returns 0.

</details>

---

#### KTPScoreTracker

**Repository:** [github.com/afraznein/KTPScoreTracker](https://github.com/afraznein/KTPScoreTracker) — **Version:** see the fleet version table — **License:** GPL v2

Verbose capture scoring — emits real-time chat notifications for each capture (with all cappers and points) and writes HLStatsX-compatible log entries (`KTP_CP_CAPTURED`, `ktp_cap_score`, `ktp_cap_summary`). End-of-match summary is sorted by points and printed to chat. Hooks DODX's `controlpoints_init`, `dod_control_point_captured`, and `dod_score_event` forwards.

**Deployment note:** a copy on disk is not a running plugin; check `plugins.ini`. The stats daemon has no handler for this plugin's log families (`ktp_cap_score`, `ktp_cap_summary`, `KTP_CP_CAPTURED`, `KTP_CAPOUT_RECOVERY`), and per-player capture data already reaches the stats database through the daemon's own capture handler, so enabling the plugin is a two-repo change. What it adds by itself is the in-chat notifications, the end-of-match summary and the capout recovery.

<details>
<summary><b>Output format & timelimit-capout recovery</b></summary>

**During match:**
```
[KTP] Axis captured POINT_ANZIO_PLAZA: PlayerOne (+2), PlayerTwo (+2), PlayerThree (+2)
```

**Server log (HLStatsX-friendly):**
```
KTP_CP_CAPTURED (cp "3") (name "POINT_ANZIO_PLAZA") (new_owner "2") (old_owner "1") (matchid "1772072225-ATL5")
"PlayerOne<17><STEAM_0:1:12345><Axis>" triggered "ktp_cap_score" (cp "3") (cpname "POINT_ANZIO_PLAZA") (points "2") (matchid "1772072225-ATL5")
"PlayerOne<17><STEAM_0:1:12345><Axis>" triggered "ktp_cap_summary" (captures "5") (cappoints "12") (matchid "1772072225-ATL5")
```

**Timelimit capout recovery (v1.1.0, 2026-04-01):** when a team captures all control points in the same engine frame that timelimit fires, the game DLL drops the capout bonus. KTPScoreTracker hooks the `Final Scores` log event (intermission marker), reads `CP_owner` for all CPs via DODX, and if a single team owns all of them awards `mp_clan_scoring_bonus_allies`/`axis` via `dodx_set_team_score` + `dodx_broadcast_team_score`. Players are notified.

Match boundaries are taken from KTPMatchHandler's `ktp_match_start` / `ktp_match_end` forwards (the four-argument `ktp_match_start` with `half`, so KTPMatchHandler 0.10.39 is the floor). The `KTP_CP_CAPTURED` / `ktp_cap_score` log lines are written only while a match is active (1.1.4); warmup captures produce chat output only. The recovery runs once per half and leaves `KTP_CAPOUT_RECOVERY` / `KTP_CAPOUT_RECOVERY_FAILED` in the log, which is the audit trail if a final score is disputed.

**Control-point index space:** the `cp_index` DODX passes to `dod_control_point_captured` and `dod_score_event` is its object-array position, which DODX keeps equal to the game DLL's own index. `g_cpName[]` is written and read in that one space. Do not remap reads onto `CP_index`, the 1-based point number, which this plugin never uses.

**Notable historical fixes:** 1.1.4 — warmup captures during the post-halftime pre-ready window were being *logged* under the previous half's still-populated match id (indistinguishable from real in-match caps to anything correlating by match id — the counter half of this leak was fixed in 1.1.3, but not the log output), and the deferred capture-flush now snapshots the userid at batch time so a disconnect inside the 0.1s flush window can't print the wrong player's name; 1.1.3 — match-id bookkeeping reset on every start, warmup-capture counters disarmed per map, and per-player capture stats cleared on disconnect (slot reuse could otherwise inherit them); 1.1.2 — gamerules guard in the capout-recovery path plus a stuck-batch fix in `dod_score_event` handling.

</details>

---

#### KTPHudObserver

**Repository:** [github.com/JimmyLockhart65616/DoD-hud-observer](https://github.com/JimmyLockhart65616/DoD-hud-observer) — **License:** MIT — **Author:** Jimmy Lockhart ("Cadaver", [@JimmyLockhart65616](https://github.com/JimmyLockhart65616)) — versioned and released from his repository, so no version is pinned here

A live broadcast overlay system for Day of Defeat 1.3, written and maintained by Jimmy Lockhart. It is not a KTP-authored plugin — it lives in Jimmy's own repository under his active development — but it is a first-class citizen of the KTP stack: it is enabled on every fleet instance and is what spectators and casters see during KTP competitive matches. The league website's server pages read the same feed for per-server match detail. It is versioned and released from his repository, not through KTP's release process.

![DoD-hud-observer broadcast overlay: live scoreboard, flag tracker, kill feed, and player bars](images/hud-observer-overview.png)
*Screenshot from [DoD-hud-observer](https://github.com/JimmyLockhart65616/DoD-hud-observer) by Jimmy Lockhart (MIT license).*

The system is two halves: the game-server plugin (`KTPHudObserver.amxx` — the piece deployed on the game servers) emits match events over HTTP, and a Node.js/React backend streams those events into an OBS browser source for broadcasters. The overlay shows real-time scoreboards, flag-capture tracking, a kill feed, and a "prone shame timer."

Its centerpiece is a per-frame closed-loop broadcast clock: the on-screen match clock is driven from the engine's own round timer rather than a plugin-side estimate, so it can't drift from what players experience. It reads DODX's `dodx_get_round_time()` native, which was added to KTPAMXX (DODX 2.7.23) specifically to give it an engine-authoritative time source.

The collaboration has run in both directions across the stack:

| Contribution | Where |
|--------------|-------|
| `dodx_get_round_time()` — engine-authoritative half clock for the HUD | KTPAMXX PR #7 (DODX 2.7.23) |
| `.override_ready_limits` — SteamID-allowlisted solo go-live, so HUD-clock work can be validated against a real live match state without twelve players | KTPMatchHandler PR #3 (0.10.145) |
| Local match-config parity for development environments | KTPInfrastructure PR #39 |
| HudObserver contract tests in the integration suite | KTPInfrastructure PR #10 |
| Reported a DODX control-point order/identity drift on multi-master maps (since addressed in DODX, which now exposes `dodx_cp_identity_resolved()`) | KTPAMXX issue #5 |

Jimmy has also contributed fixes to the wider stack found through HudObserver development, including the KTPAdminAudit `.changemap` task-scheduler corruption fix (2.7.14) and the DODX forwards-stall fix (KTPAMXX 2.7.13). Screenshots of the HUD in action are in [his repository's README](https://github.com/JimmyLockhart65616/DoD-hud-observer).

---

### Supporting Infrastructure

#### Discord Relay

**Repository:** [github.com/afraznein/KTPDiscordRelay](https://github.com/afraznein/KTPDiscordRelay)
**Platform:** Google Cloud Run (Node.js 22/Express)
**License:** MIT

**1.1.x (2026-07):** moved off Node 20 (EOL) to `node:22-alpine`, deleted a dead OAuth flow and its dependency, switched to timing-safe auth comparison, and removed the unauthenticated debug endpoints. 1.1.1 tightened the retry contract: 5xx retries are idempotent-only (no duplicate embeds/DMs when a request committed before the error), every upstream fetch carries a 10s timeout, and message truncation is surrogate-pair-safe.

**Since August 2026:** the relay accepts a second secret for the length of a rotation window (`RELAY_LEGACY_SECRET`, deployed 2026-08-19), carries per-caller keys with mention scoping (`RELAY_KEYS_JSON`), and gained `POST /thread`. The live revision is identified in the fleet version table by its Cloud Run revision and image digest, not by a version string: `package.json` and the changelog have disagreed about the label before.

<details>
<summary><b>HTTP Relay Architecture</b></summary>

#### Purpose

Game servers need to send notifications to Discord, but:
- Direct Discord API calls face Cloudflare challenges
- Exposing webhook URLs on game servers is insecure
- Rate limiting needs proper handling with retries
- Multiple services need Discord access (plugins, scripts)

The relay acts as a stateless, secure proxy between KTP services and Discord API V10.

#### Design Philosophy

**Stateless Operation:**
- Each request is independent/asynchronous
- No sessions or background processes
- Can scale to zero; production keeps one warm instance (see Deployment)

**Transparent Forwarding:**
- Minimal transformation of data
- All business logic lives in client applications
- Relay only handles auth, rate limits, and retries

#### Clients

```
┌─────────────────────────┐
│  KTP Match Handler      │
│  (AMX ModX Plugin)      │
│  - Pause events         │
│  - Match notifications  │
│  - Player disconnects   │
└────────┬────────────────┘
         │ HTTPS + X-Relay-Auth
         ↓
┌─────────────────────────┐      ┌─────────────────────────┐
│  KTP Discord Relay      │ ←──→ │  Discord API V10        │
│  (Cloud Run)            │      │  - Channels             │
│  - Auth validation      │      │  - Messages             │
│  - Request forwarding   │      │  - Reactions            │
│  - Retry logic          │      │                         │
└────────┬────────────────┘      └─────────────────────────┘
         ↑ HTTPS + X-Relay-Auth
┌────────┴────────────────┐         ┌─────────────────────────┐
│  KTP Score Parser       │         │  KTPScoreBot-           │
│  (Google Apps Script)   │         │  WeeklyMatches          │
│  - Match statistics     │         │  (Google Apps Script)   │
└─────────────────────────┘         │  - Weekly recaps        │
                                    │  - Leaderboards         │
                                    └─────────────────────────┘
```

The diagram shows the original callers. Others now use the same contract: the data server's monitoring, restart and alert scripts, KTPFileDistributor's distribution embeds, the anti-cheat verdict embeds (whose Acknowledge button rides the `components` passthrough), and the league website, which opens roster-vote threads through `POST /thread`.

#### API Endpoints

| Endpoint                    | Method | Purpose                          |
|-----------------------------|--------|----------------------------------|
| `/reply`                    | POST   | Send message to Discord channel (embeds, reply reference, `allowed_mentions`, `components`; content cut at 1900 chars) |
| `/edit`                     | POST   | Edit existing message (optional scoped `allowed_mentions`) |
| `/delete/:channelId/:msgId` | DELETE | Delete message                   |
| `/thread`                   | POST   | Create a thread on a channel, or from a message when `messageId` is given |
| `/react`                    | POST   | Add reaction to message          |
| `/reactions`                | GET    | List users who reacted, with their guild roles |
| `/messages`                 | GET    | Fetch recent messages            |
| `/message/:channelId/:msgId`| GET    | Fetch specific message           |
| `/channel/:channelId`       | GET    | Get channel information          |
| `/dm`                       | POST   | Send direct message to user (1900-char cap) |
| `/health`                   | GET    | Health check and env validation (unauthenticated) |
| `/`                         | GET    | Root liveness (unauthenticated)  |
| `/whoami`                   | GET    | Get bot identity (authenticated) |

Unauthenticated debug endpoints (`/whoami-public`, `/httpcheck`) were removed in 1.1.0.

`POST /thread` takes `{ channelId, name, messageId?, autoArchiveDuration? }` and returns Discord's channel object. A thread is a channel, so the caller then posts into it with `/reply` and reacts with `/react`, passing the thread id as `channelId`. The name is cut at Discord's 100-character cap, and `autoArchiveDuration` must be one of Discord's four values (60, 1440, 4320, 10080). The route never pings on its own.

#### Request Format

**Send message (POST /reply):**
```json
{
  "channelId": "1234567890123456789",
  "content": "Message text",
  "embeds": [{
    "title": "Match Started",
    "description": "Map: dod_charlie",
    "color": 65280
  }],
  "referenceMessageId": "987654321098765432"
}
```

**Authentication:**
- Header: `X-Relay-Auth: your-shared-secret`
- `requireAuth` fails closed: with `RELAY_SHARED_SECRET` unset, or with no header on the request, every authenticated endpoint answers 401. All comparisons hash both sides and use `crypto.timingSafeEqual`.
- The header is checked first against each entry of `RELAY_KEYS_JSON` (a JSON array of `{id, secret, mentions:[...]}`), then against `RELAY_SHARED_SECRET`, then, only while a rotation is in progress, against `RELAY_LEGACY_SECRET`. An entry with an empty secret is dropped at startup with an error line, because an empty configured secret would otherwise match an absent header.
- A caller matched by its own key may name only the role and user IDs on its `mentions` list in `allowed_mentions`; `parse: ["everyone"|"roles"|"users"]` and `replied_user: true` are refused. `/reply` and `/edit` answer 403 `mention_not_allowed` before anything reaches Discord. A caller on the shared or legacy secret is a wildcard caller with the old unrestricted passthrough.
- With no `allowed_mentions` in the request the relay sends `{ parse: [] }`, so a message pings nobody unless the caller asks for it.
- Every legacy-secret hit logs `AUTH_LEGACY_SECRET_USED path=...`. That line going quiet is the evidence a rotation window can be closed. The window exists because game servers re-read their relay secret only at the nightly restart, so a hard cutover would strand every caller for up to a day.

#### Retry Logic

`fetchWithRetries(url, options, { retries = 2, backoffMs = 600 })` wraps every Discord call:

- Each attempt carries a 10-second `AbortSignal.timeout`, so a hung Discord response cannot hold a Cloud Run request slot for the platform deadline.
- `429` retries on every method and honors `Retry-After` (numeric seconds or an HTTP date, capped at 60 seconds).
- A `5xx`, a transport error or a timeout retries only for idempotent methods, with exponential backoff from `backoffMs`. On a `POST` or `PATCH` it is terminal: Discord may already have committed the message, and resending would post a duplicate.
- Guild emoji lookups are cached in memory for 60 seconds.

#### Deployment

```bash
gcloud run deploy discord-relay \
  --source . \
  --region us-central1 \
  --platform managed \
  --allow-unauthenticated \
  --update-env-vars "RELAY_SHARED_SECRET=xxx,DISCORD_BOT_TOKEN=xxx" \
  --memory 512Mi \
  --concurrency 80 \
  --timeout 300
```

Use `--update-env-vars`, never `--set-env-vars`: the latter replaces the whole environment block and silently drops every variable not named on that line, including `RELAY_KEYS_JSON`. After any env change, describe the service and confirm the variables you did not touch are still present. Env vars carry over between revisions, so a code-only redeploy needs none of them.

Cloud Run scales the service to zero unless a minimum instance count is set. Production has kept one warm instance since 2026-09-28: a caller's first request after a quiet spell otherwise met a cold container, which the plugins' short curl timeout does not survive. The KTPHLTVRecorder 1.7.4 note below describes how that surfaced on the fleet.

</details>

---

#### KTPHLStatsX

**Repository:** [github.com/afraznein/KTPHLStatsX](https://github.com/afraznein/KTPHLStatsX)
**Platform:** HLStatsX:CE Fork (Perl daemon + MySQL)
**License:** GPL v2
**Base:** HLStatsX:CE by NomisCZ

**v0.3.x Architecture (Major Rewrite):**
- **Drain-then-process UDP** (v0.3.0) - Drains all available packets (up to 500) into a queue before processing any, preventing kernel buffer overflow during burst periods
- **Batched frag UPDATEs** (v0.3.0) - Roles/Weapons/Maps_Counts UPDATEs replaced with in-memory hash increments flushed every 30 seconds, reducing per-frag MySQL round-trips from 4 to 0
- **Event queue 10→100** (v0.3.0) - Reduces multi-row INSERT frequency with 30-second staleness flush
- **Per-half stat breakdown** (v0.3.1) - Event tables record `half` column (1=1st, 2=2nd, 3+=OT). `ktp_match_stats` aggregates per-half rows plus a `half=0` total row
- **Damage + score aggregation** (v0.3.1) - per-player damage and score per half in `ktp_match_stats`. Damage originally came from a JOIN on `hlstats_Events_Statsme`; it is now `SUM(damage_capped)` from the per-hit `ktp_damage_events` ledger, because a StatsMe flush is attributed by when it happens to flush. Score still accumulates in memory from weaponstats lines
- **Headshot tracking fix** (v0.3.2) - `headshot_kill` handler was dead code (unreachable `elsif` branch); moved before generic action handling
- **Accumulator flush time-gated** (v0.3.4) - the batched-UPDATE flush was running on nearly every housekeeping pass instead of its intended interval
- **Missing actions now log** (v0.3.5) - an event naming an action absent from `hlstats_Actions` used to vanish without trace; it now says so
- **The empty-quoted-field parser fix + the receive-buffer request** (0.3.6, deployed 2026-08-14 ahead of the tag) - two production fixes worth their lessons: the log-line property parser silently swallowed the field *after* an empty quoted value (`"(.+?)"` cannot match an empty value, so the lazy match ran on to the next quote pair), which is how malformed match ids seeded downstream tables; and the daemon had been *asking* the kernel for a small UDP receive buffer while the host's `rmem_max` ceiling had been raised far higher — a ceiling is not a request, so raising it changed nothing until the daemon's own `setsockopt` request (`$want_rcvbuf`) was raised to match. The daemon logs its actual granted buffer size at startup, and warns when the kernel granted less than it asked for, so this class is visible. 0.3.14 completed the parser fix: an empty quoted field is now *absent* from the property hash rather than a present empty string, which had been defeating every downstream default

**Since August 2026 (0.3.6 onward) the daemon has grown from a match tagger into the ingest side of a per-match telemetry contract.** The pieces a maintainer needs:

- **Producer clocks, not receipt time.** Capture markers from KTPAMXX's `stats_logging` plugin are buffered on the game server and can arrive seconds late. Each carries the producer's `event_epoch`, match id and half, and `ktpResolveProducerEventContext` accepts a row only when that epoch falls inside exactly one `ktp_matches` interval for that server and match. Zero intervals, an overlap, or a half that disagrees all fail closed. Since KTPMatchHandler 0.10.185 the interval boundaries themselves come from the producer too: `KTP_MATCH_START` and `KTP_HALF_END` carry `(event_epoch "N")`, and the daemon stores `FROM_UNIXTIME(N)` when N is within a bounded lag and lead of its own clock, falling back to `NOW()` and raising `KTP_BOUNDARY_CLOCK` otherwise
- **Capture manifest and capability gating.** At the start of each half the producer sends `KTP_CAPTURE_MANIFEST` with its version, schema ordinal and a capability list. `ktpValidateCaptureManifestPayload` accepts schema 21 through 26, and only a persisted manifest authorizes the manifest-gated streams for that exact server, match and half. A refused manifest drops every gated stream for the half, so the daemon must always ship ahead of a producer that raises the ordinal. Streams added since schema 24 (`move`, `aim_vis`, `shot_miss`) are gated on a capability name instead of a new ordinal, so a producer running ahead of its daemon loses one stream rather than the whole half
- **Capture health and gap repair.** Every marker carries a per-stream producer sequence. At the end of a half the producer sends `KTP_CAPTURE_HEALTH` rows and the daemon reconciles attempted, enqueued, dropped and emitted counts against what it received, accepted and rejected, into `ktp_capture_health`. When a sequence gap opens the daemon asks the game server to re-log the missing lines over the rcon session it already holds (`ktp_capture_resend <stream> "<seq,...>"`, rate-limited per server and capped per command; 0.3.23). A resent line is admitted only while its sequence is still missing. Rejections are tallied by normalised reason into `rejection_reasons` (migration 044), and `KTP_CAPTURE_STREAM_SILENT` warns when a stream a busy half cannot honestly lack reports nothing
- **Batched high-volume streams.** Shots, shot misses and position samples are queued and written as multi-row INSERTs, because a synchronous INSERT per shot would stall UDP intake for every stream on the daemon's single thread
- **Alarms independent of `DebugLevel`.** `printAlarm` bypasses the debug gate for the bounded, data-loss class of messages (a silent stream, an unseeded action). The per-event `KTP_*_DROP` lines stay on `printEvent` because their volume is unbounded
- **SIGTERM flushes and exits 0** (0.3.22); `SIGHUP` re-reads the database config and the `hlstats_Actions` cache but never reloads `hlstats.pl`, so a code change needs a restart and a newly seeded action code needs only the HUP
- **Identity is the md5 of the deployed `scripts/hlstats.pl`.** There is no build step, the startup banner prints the upstream HLStatsX:CE version from the database, and the `VERSION` file does not track behaviour (different builds have shipped under one value). Compare against `git show origin/main:scripts/hlstats.pl | md5sum`; the live commit is in the fleet version table

<details>
<summary><b>Match-Based Statistics Tracking</b></summary>

#### The Problem

Standard HLStatsX tracks **all player activity** regardless of context:
- Warmup kills mixed with match kills
- Practice rounds counted in stats
- No way to query "stats from match X"
- Impossible to generate per-match leaderboards

#### Architecture Position

```
┌─────────────────────────────────────────────────────────────┐
│  Layer 5: Readers                                           │
│  Match-report generator (KTPInfrastructure) → league site   │
│  HLStatsX web (PHP), analytics queries                      │
└─────────────────────────────────────────────────────────────┘
                     ↑ Reads from MySQL
┌─────────────────────────────────────────────────────────────┐
│  Layer 4: KTP HLStatsX Daemon (Perl) ← THIS COMPONENT       │
│  - Processes KTP_MATCH_START / HALF_END / MATCH_END         │
│  - Tags stock events with match_id and half                 │
│  - Validates and stores capture markers in ktp_* ledgers    │
└─────────────────────────────────────────────────────────────┘
                     ↑ Receives log events via UDP
┌─────────────────────────────────────────────────────────────┐
│  Layer 3: DODX Module + stats_logging plugin (KTPAMXX)      │
│  - Flushes weapon stats on match end                        │
│  - Emits capture markers (frag context, damage, shots...)   │
└─────────────────────────────────────────────────────────────┘
                     ↑ Plugin natives
┌─────────────────────────────────────────────────────────────┐
│  Layer 2: KTP Match Handler (AMX Plugin)                    │
│  - Triggers match start/end, generates unique match IDs     │
│  - Logs KTP_MATCH_START / HALF_END / MATCH_END and          │
│    KTP_ROUND_FREEZE / KTP_ROUND_LIVE                        │
│  - Calls dodx_set_match_id(), dodx_flush_all_stats()        │
└─────────────────────────────────────────────────────────────┘
```

#### Data Flow

```
WARMUP PHASE:
  Players join, practice
  Stats accumulate in DODX memory
  Stock events reach the daemon untagged (match_id NULL, half 0)

MATCH START (all players .ready):
  1. dodx_flush_all_stats()     → Log warmup stats (NO matchid)
  2. dodx_reset_all_stats()     → Clear all counters
  3. dodx_set_match_id(id)      → Set match context
  4. log "KTP_MATCH_START"      → Daemon upserts the ktp_matches row for this half
  5. KTP_CAPTURE_MANIFEST       → Daemon authorizes the capture streams for this half

DURING A HALF:
  KTP_ROUND_LIVE / KTP_ROUND_FREEZE toggle receipt-time tagging, so
  freeze-time kills keep their half but carry no match_id
  Kills/deaths logged WITH match_id while the round is live
  Capture markers stored against the producer's own match, half and clock

HALF END:
  1. log "KTP_HALF_END"         → Daemon sets end_time, clears the context
  2. KTP_CAPTURE_HEALTH         → Producer/daemon counts reconciled per stream
  Second half and OT rounds repeat MATCH START with the same match id

MATCH END:
  1. dodx_flush_all_stats()     → Log match stats (WITH matchid)
  2. log "KTP_MATCH_END"        → Daemon aggregates ktp_match_stats
  3. dodx_set_match_id("")      → Clear context

POST-MATCH:
  Future stats have match_id = NULL again
```

`ktp_matches` holds one row per half, keyed `(match_id, half)`: 1 and 2 are the regulation halves, 3 and up are overtime rounds. A count of matches taken from it without grouping is doubled.

#### KTP Event Types

The daemon assigns its own event type numbers to KTP lines. Bare `KTP_*` verbs are logged by KTPMatchHandler or `stats_logging` directly; "marker" rows arrive as ordinary `"<player>" triggered "<name>"` lines from the capture plugin's buffer.

| Type | Line | Handler | Effect |
|------|------|---------|--------|
| 600 | `KTP_MATCH_START` | `doEvent_KTPMatchStart` | Set match context, upsert the `ktp_matches` row for the half, close the previous half if its end was lost |
| 601 | `KTP_MATCH_END` | `doEvent_KTPMatchEnd` | Flush queues, aggregate `ktp_match_stats` per half plus the `half = 0` total |
| 602 | `KTP_HALF_END` | `doEvent_KTPHalfEnd` | Set the half's `end_time`, clear context for the inter-half gap |
| 603 / 604 | `KTP_ROUND_FREEZE` / `KTP_ROUND_LIVE` | inline | Pause and resume receipt-time `match_id` tagging |
| 605 | `damage` marker | `doEvent_KTPDamage` | Per-hit row in `ktp_damage_events` |
| 606 | `break_context` marker | inline | Annotate the matching `cap_break` action row, claimed once |
| 607 | `KTP_FLAG_POSITION` | `doEvent_KTPFlagPosition` | Upsert static per-map flag facts |
| 608 | `position_sample` marker | `doEvent_KTPPosition` | Periodic roster position sample (batched) |
| 609 | `dod_capture_area` line | `doEvent_KTPFlagCapture` | Per-player capture completion |
| 610 | `KTP_FLAG_STATE` | `doEvent_KTPFlagState` | Flag-ownership baseline and owner changes |
| 611 | `life_boundary` marker | `doEvent_KTPLifeBoundary` | Validated life start/end |
| 612 | `KTP_CAPTURE_MANIFEST` | `doEvent_KTPCaptureManifest` | Validate and persist the producer contract for the half |
| 613 | `KTP_CAPTURE_HEALTH` | `doEvent_KTPCaptureHealth` | Reconcile producer and daemon counts by stream |

The later streams are dispatched by name rather than by a documented type number: `KTP_OBJECTIVE_ATTEMPT`, `KTP_GRENADE_ENTITY`, `KTP_GRENADE_THROW`, `KTP_SCORE_EVENT`, `KTP_PLAYER_STATE` and `KTP_DUEL` as bare verbs, and `team_membership`, `shot`, `shot_miss`, `move_census` and `aim_vis` as markers, each with a `doEvent_KTP*` handler of the matching name. `frag_context` and `assist` ride the stock player-action path: `frag_context` annotates the `hlstats_Events_Frags` row for the same killer, victim and weapon in the same producer second, and the canonical assist is written to `ktp_assist_events` beside the stock rating-neutral action.

Adding a marker stream means naming it in several hand-maintained whitelists in `hlstats.pl` (authorization, sequence map, capture-health allow-list, silent-stream gate and others). Missing the capture-health allow-list is the dangerous one: the producer emits a health row for every stream it knows, and an unknown type rejects health for the whole half. Each stream therefore has a `selftest-*.pl` that asserts membership in every list, enumerated in `corpus-regression.yml`.

#### Log Event Format

**From KTP Match Handler:**
```
L 12/17/2025 - 14:30:00: KTP_MATCH_START (matchid "KTP-1734355200-dod_charlie") (map "dod_charlie") (half "1st") (type "0") (event_epoch "1734355800")
L 12/17/2025 - 14:50:00: KTP_HALF_END (matchid "KTP-1734355200-dod_charlie") (map "dod_charlie") (half "1st") (event_epoch "1734357000")
L 12/17/2025 - 15:15:00: KTP_MATCH_END (matchid "KTP-1734355200-dod_charlie") (map "dod_charlie")
```

`type` is KTPMatchHandler's match-type enum (0 official, 1 scrim, 2 12man, 3 draft, 4 KTP OT, 5 draft OT) and is stored on `ktp_matches.match_type`; an absent or invalid value stays NULL and is never selected by type-based retention. `type` and `event_epoch` are both optional on the wire, so an older producer still parses.

`getProperties` parses the `(key "value")` tail. An empty quoted field is treated as absent, and a `KTP_MATCH_START` with no match id is ignored.

#### MySQL Schema

The schema is `sql/ktp_schema.sql` plus the numbered `sql/migrate_NNN_*.sql` files, applied in order; the base file is not a roll-up of later migrations. Migrations land before the daemon that names their columns, never after: schema ahead of code is harmless, while code ahead of schema loses whole statements. KTP-owned tables pin `utf8mb4_unicode_ci` to match the stock event tables (migration 013), except the report stores, which are `utf8mb4_bin`.

**Columns added to stock tables:**
- `match_id` on `hlstats_Events_Frags`, `_Teamkills`, `_Suicides` and `_PlayerActions`
- `half` on `hlstats_Events_Frags`, `_Teamkills`, `_Suicides` and `_Statsme`. On an event table `half = 0` means no match context, not a total. `hlstats_Events_PlayerActions` has no `half` column
- On `hlstats_Events_Frags`: the frag-context columns (stance, clip, positions, view angles), `frag_context_recorded` (a marker claimed this row) and `frag_context_certified` (every property on it validated), `headshot_observed` provenance, producer match/half/clock columns, and `causal_parent_life_sequence`
- On `hlstats_Events_PlayerActions`: break-context columns (`contester_count`, `time_remaining`, nullable `is_capout`) and `break_context_recorded`

**Match spine:**

| Table | Holds |
|-------|-------|
| `ktp_matches` | One row per half: match id, server, map, half, match type, start and end time |
| `ktp_match_players` | Roster per match. A player enters it through a recorded enemy frag, so one who never took part in one is absent even if other ledgers hold their events |
| `ktp_match_stats` | Derived kills, deaths, headshots, teamkills, suicides, damage and score per player per half, plus a `half = 0` total row. Damage is `SUM(ktp_damage_events.damage_capped)`, and is NULL (not 0) for a half with no damage ledger |

**Capture contract:**

| Table | Holds |
|-------|-------|
| `ktp_capture_manifests` | Per-half producer version, schema ordinal, capabilities, map BSP SHA-256 and the lag-compensation ceiling in force |
| `ktp_capture_health` | End-of-half producer-versus-daemon reconciliation per stream, with gap, repaired and rejection-reason columns |

**Per-match ledgers** (each row carries server, match, half and, where the producer supplies it, a producer sequence used as the dedup key):

| Table | Holds |
|-------|-------|
| `ktp_damage_events` | Per-hit ledger, raw and capped, with health before and after |
| `ktp_assist_events` | Canonical producer-time assists |
| `ktp_life_events` | Validated life starts and ends, with per-life shot counts |
| `ktp_team_membership_events` | Authoritative team transitions |
| `ktp_position_samples` | Periodic roster positions with explicit alive/spectator state and map revision |
| `ktp_shot_events` | One row per weapon actuation: shooter position, facing, stance and movement, target state, hitgroup, and the per-shot rewind group |
| `ktp_shot_miss_events` | The trace ray of a shot, joined to `ktp_shot_events` by sequence |
| `ktp_flag_captures` | Per-player capture completions, with a `provenance` column separating recorded rows from backfilled ones |
| `ktp_flag_positions` | Static per-flag facts per map |
| `ktp_flag_state_events` | One baseline row per flag per half, then owner changes only |
| `ktp_objective_attempt_events` | Append-only capture start/complete/stop facts; a terminal whose start was lost is kept as left-censored |
| `ktp_grenade_entity_events` | Tracked/removed facts for hand, stick and Mills grenades. `removed` is not proof of an explosion |
| `ktp_grenade_throw_events` | The throw, with thrower position and view angles |
| `ktp_score_events` | Engine score attribution per player, with the half clock |
| `ktp_duel_stats` | Per-(attacker, victim) hit matrix as a delta per half |
| `ktp_player_state_events` | Prone and bipod-deploy edges |
| `ktp_move_census` | Per-player movement and footstep histograms per producer window. Also holds untracked windows (`match_id` NULL, `half` 0), so a tracked figure must filter on `match_id` |
| `ktp_aim_vis` | Per-player aim/visibility sampling census per flush interval |

**Derived and report stores** (the daemon does not write these):

| Table | Holds |
|-------|-------|
| `ktp_hitreg_quality` | One row per finished half, computed by a KTPInfrastructure health job |
| `ktp_match_reports` | Append-only match-report revisions as JSON, with a schema version, quality status and `publishable` flag |
| `ktp_web_season_aggregates` | Append-only season aggregate payloads by kind |

`ktp_match_reports` is not one row per match: regeneration inserts a new revision and a schema bump adds a new generation, so select the latest row per match. The generator is `scripts/report_service.py` in KTPInfrastructure, which reads the tables above, writes these two, and `report_sync.py` pushes publishable reports and aggregates to the league website. The website never recomputes scoring.

Two conventions hold across the ledgers. An absent or unusable measurement is stored NULL, never 0, wherever 0 is a legal reading. And every `DATETIME` is written through `FROM_UNIXTIME()`, so it renders in the database session's zone; `event_epoch` is the only true epoch.

Retention is owned by KTPInfrastructure's match-type retention job, not by the daemon or the migrations. A new per-match ledger has to be added to that job, and readers need a per-table `GRANT SELECT` before they can see it.

#### SQL Views

`sql/ktp_schema.sql` defines two convenience views, `ktp_match_leaderboard` and `ktp_recent_matches`, over `ktp_matches`, `ktp_match_players` and `ktp_match_stats`.

#### Sample Queries

**Count match vs non-match kills:**
```sql
SELECT
    CASE WHEN match_id IS NULL THEN 'Warmup/Practice' ELSE 'Match' END AS type,
    COUNT(*) AS kill_count
FROM hlstats_Events_Frags
WHERE eventTime > DATE_SUB(NOW(), INTERVAL 7 DAY)
GROUP BY (match_id IS NULL);
```

</details>

---

#### KTPFileDistributor

**Repository:** [github.com/afraznein/KTPFileDistributor](https://github.com/afraznein/KTPFileDistributor)
**Platform:** .NET 8 Worker Service (Linux VPS)
**License:** MIT

**1.1.3 (2026-07):** a rename now emits a delete for the old remote path (renamed files no longer leave stale copies on targets), and a bad SSH key for one server fails just that server's result instead of faulting the whole distribution batch.

**1.1.4 to 1.2.2 (2026-08 to 2026-09):** a failed delete no longer reports success and one failing file no longer aborts the rest of a server's batch (1.1.4); each target in `servers.json` can carry `includePatterns` and `excludePatterns` (1.2.0); `WatchPatterns` actually replaces the compiled-in default instead of being appended to it (1.2.1); and a target that a filter excludes from a whole batch is reported as skipped rather than as an instant success (1.2.2).

<details>
<summary><b>Automated File Distribution</b></summary>

#### Purpose

Maps, configs and other game files have to be identical on every game server and, for client downloads, on the FastDL docroot. Manual copying is error-prone and time-consuming.

KTPFileDistributor automatically:
1. Watches one directory tree for created, changed, renamed and deleted files
2. Debounces rapid changes into one batch
3. Applies the batch over SFTP to every enabled target, in parallel
4. Reports the result to Discord through the relay

It is not the path plugin and module binaries take to the fleet. Those are staged as `.new` files over SSH by the wave tooling and swapped at the nightly restart; `*.amxx` was removed from the default watch list in October 2026.

#### Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  Data server                                                 │
│  WatchDirectory (FileSystemWatcher, subdirectories included) │
│  e.g. maps/dod_example.bsp, dodserver.cfg, addons/.../x.ini  │
└───────────────────────────────────────┬─────────────────────┘
                                        │ Created / Changed / Renamed / Deleted
                                        ↓
┌─────────────────────────────────────────────────────────────┐
│  KTPFileDistributor (.NET 8 Worker Service)                  │
│  - WatchPatterns filter                                      │
│  - ChangeDebouncer (DebounceDelayMs, 5000 by default)        │
│  - SSH.NET SFTP client, MaxConcurrentUploads at a time       │
│  - Per-target includePatterns / excludePatterns              │
└───────────────┬─────────────────────┬───────────────────────┘
                │ SFTP                │ SFTP
                ↓                     ↓
┌───────────────────────┐   ┌───────────────────────┐
│  Game server targets  │   │  FastDL target        │
│  remoteBasePath =     │   │  remoteBasePath =     │
│  the instance's dod/  │   │  the public docroot   │
└───────────────────────┘   └───────────────────────┘
                │
                ↓ POST to the Discord relay
┌───────────────────────┐
│  Discord embed:       │
│  per-target result,   │
│  skips named apart    │
└───────────────────────┘
```

A path keeps its position relative to the watch directory: `maps/x.bsp` under the watch root lands at `<remoteBasePath>/maps/x.bsp` on every target, and missing remote directories are created.

#### Configuration

`appsettings.json` (service settings):

```json
{
  "AppSettings": {
    "WatchDirectory": "/home/dod/distribute",
    "WatchPatterns": [ "*.bsp", "*.txt", "*.bmp", "*.cfg", "*.wad", "*.res", "*.mdl", "*.spr", "*.wav", "*.ini", "*.tga" ],
    "IncludeSubdirectories": true,
    "DebounceDelayMs": 5000,
    "MaxConcurrentUploads": 5,
    "UploadRetryCount": 3,
    "RetryDelayMs": 2000,
    "ConnectionTimeoutSeconds": 30
  },
  "Discord": {
    "Enabled": true,
    "RelayUrl": "https://<RELAY_HOST>/reply",
    "AuthSecret": "<RELAY_SHARED_SECRET>",
    "ChannelId": "<CHANNEL_ID>",
    "NotifyOnSuccess": true,
    "NotifyOnFailure": true
  }
}
```

`servers.json` (targets, read at startup from the service's working directory):

```json
[
  {
    "name": "Game server 1",
    "host": "<GAME_SERVER_HOST>",
    "port": 22,
    "username": "<SSH_USER>",
    "privateKeyPath": "<PATH_TO_PRIVATE_KEY>",
    "remoteBasePath": "<INSTANCE_DIR>/serverfiles/dod",
    "excludePatterns": ["configs/servernamedefault.cfg", "configs/servername.cfg"],
    "enabled": true
  },
  {
    "name": "FastDL",
    "host": "localhost",
    "port": 22,
    "username": "<SSH_USER>",
    "privateKeyPath": "<PATH_TO_PRIVATE_KEY>",
    "remoteBasePath": "<FASTDL_DOCROOT>/dod",
    "includePatterns": ["*.bsp", "*.wad", "*.mdl", "*.spr", "*.wav", "*.tga", "*.bmp", "*.txt", "*.res", "*.ztmp"],
    "enabled": true
  }
]
```

A target may authenticate with `password` or with `privateKeyPath` (and optional `privateKeyPassphrase`). Both files hold credentials and stay out of the repository; only `servers.example.json` is tracked.

**Pattern rules** (one shared `PatternMatcher` for `WatchPatterns` and the per-target lists): `*.ext` matches at any depth, case-insensitively; `*.*` matches everything; any other pattern must equal the whole watch-relative path. A pattern with a `*` in any other shape (`maps/*`, `**/*.cfg`) matches nothing, and the service logs a startup warning for it. An empty `WatchPatterns` means "watch every file". The compiled-in default must stay empty: .NET's configuration binder appends configured list items to an existing default, which is how a `"*.*"` default survived every configured value until 1.2.1.

**Per-target filters:** a target accepts a path when it matches `includePatterns` (or that list is empty) and does not match `excludePatterns`; an exclude always wins. A path a target does not accept is neither uploaded to it nor deleted from it. Each target's lists are logged at startup, because a misspelled key deserializes to an empty list and the filter then fails open. The FastDL target is an allow-list on purpose: a deny-list gates only the extensions someone already thought of, so a type added to `WatchPatterns` later would publish itself to a public docroot. The cost runs the other way: an asset type missing from the allow-list never publishes and clients get a 404, so re-check it whenever `WatchPatterns` widens. Filters apply from the moment they are configured and do not clean up files a target already holds.

#### Operational facts

In production the watched directory is a **live deploy surface, not a staging area**.

- **Timing.** The debounce waits `DebounceDelayMs` after the last change in a burst, then the batch fans out to all targets with at most `MaxConcurrentUploads` connections at once. A single small file reaches every target some tens of seconds after it is written, and a multi-file map batch takes longer. Poll every target until it converges instead of reading one early sweep as the result.
- **Deletions sync.** Removing a file from the watch tree deletes it on every target that accepts the path.
- **A rename fires a delete.** `OnFileRenamed` queues an upload for the new name when it matches the watch patterns and a delete for the old name when that matched. Renaming `x.cfg` to `x.cfg.bak` to "park" it therefore deletes `x.cfg` fleet-wide. Copy, never move or rename, inside the tree.
- **There is no startup scan.** The service reacts to filesystem events only, so a pattern change plus a restart distributes nothing until the next write.
- **Everything matching a watch pattern ships**, including files nobody meant to deploy. Before 1.2.1 that was every file: an editor backup and `sed`'s own temp file were both replicated fleet-wide. Edit outside the tree and copy the finished file in with an in-place write, and keep backups somewhere else entirely.
- **Un-distributing a per-instance file takes two passes.** Removing the source first deletes the file everywhere; cleaning the targets first lets the watcher re-push it. Add a per-target exclude, or fix the instances and then remove the source, verifying after each step.
- **A green embed proves the transfer, not the content.** Failures are retried `UploadRetryCount` times per target, per file; a target that still fails turns the batch red with the offending paths named.

#### Systemd Service

```ini
# ktp-file-distributor.service
[Unit]
Description=KTP File Distributor Service
After=network.target

[Service]
Type=notify
User=dod
Group=dod
WorkingDirectory=/opt/ktp-file-distributor
ExecStart=/opt/ktp-file-distributor/KTPFileDistributor
Restart=always
RestartSec=10
SyslogIdentifier=ktp-file-distributor

# Security hardening
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true
ReadWritePaths=/opt/ktp-file-distributor/logs
ReadWritePaths=/home/dod/distribute

[Install]
WantedBy=multi-user.target
```

</details>

---

#### KTPHLTVRecorder

**Repository:** [github.com/afraznein/KTPHLTVRecorder](https://github.com/afraznein/KTPHLTVRecorder)
**Platform:** AMX/Pawn Plugin
**License:** GPL-3.0
**Requires:** KTPMatchHandler (for forwards), Curl module (for HTTP API)

Since 1.7.0 (April 2026), **recording is always-on and the plugin never starts or stops it.** Each HLTV instance's own config carries a `record auto_<alias>` line, so a demo is being written from the moment HLTV boots. The plugin's jobs shrank to three:

1. **Health check at match start** — `GET /hltv/<port>/state` against the HLTV API; if the API is unreachable, the paired HLTV is down, or it is up but not recording, players get a chat warning before the match goes live instead of discovering a missing demo afterward. Two pre-flight paths skip the check and print the optimistic announcement unverified: an incomplete config (including an unset `hltv_api_key`) and a failed `curl_easy_init()`.
2. **`.hltvrestart` admin command** — `POST /hltv/<port>/restart` (ADMIN_RCON), logged to Discord audit.
3. **Match-window markers** — structured `MATCH_WINDOW_OPEN` / `MATCH_WINDOW_CLOSE` log lines around each match, which the data server's renamer service consumes. Their format is a contract with the renamer and must stay stable:

```
[KTP HLTV] MATCH_WINDOW_OPEN  match_id=<id> half=<h> match_type=<t> map=<m> hltv_port=<p> wall_time=<unix> enabled=<0|1>
[KTP HLTV] MATCH_WINDOW_CLOSE match_id=<id> match_type=<t> map=<m> hltv_port=<p> wall_time=<unix> score=<a>-<b>
[KTP HLTV] MATCH_WINDOW_CLOSE match_id=<id> match_type=<t> map=<m> hltv_port=<p> wall_time=<unix> reason=<secondhalf_cancel|forcereset>
```

OPEN is logged from KTPMatchHandler's `ktp_match_start` forward (once per half) and CLOSE from `ktp_match_end`. The third form (introduced in 1.8.0) is logged from `ktp_match_aborted`, which KTPMatchHandler 0.10.188 fires on a second-half `.cancel` and on `.forcereset`, the two closes that fire no `ktp_match_end`. It carries `reason=` where `score=` would be, because there is no final score. `match_type` is always lowercase (`ktp`, `scrim`, `12man`, `draft`, `ktpot`, `draftot`): the renamer and the organizer both parse it with a lowercase-only pattern.

The forwards are matched by name at runtime. Since 1.8.0 the plugin builds against `ktp_matchhandler.inc`, so a handler whose signature drifts from KTPMatchHandler's is a compile error instead of a forward that silently never fires. The `MatchType` enum is still a local mirror of KTPMatchHandler's and must be kept in step.

<details>
<summary><b>Why the record/stop model was retired (1.5.x → 1.7.0)</b></summary>

The original design sent `record <name>` at match start and `stoprecording` at match end. An April 2026 fleet audit found dozens of misfiled demos, and the root cause was structural: HLTV silently ignores a `record` command while already recording, keeping the original basename across match and half boundaries. Layering verification and retry state machines on top (1.6.0) reduced but couldn't eliminate the problem — per-match record commands were the wrong primitive.

The replacement ("always-on + rename"):
- **HLTV cfg-driven recording** — every HLTV instance records continuously to `auto_<alias>`-stamped files. Nothing at match time can fail to start a recording, because nothing at match time starts one.
- **`hltv-demo-renamer` service** (data server, Python/systemd) — tails the game hosts' logs over SSH for the plugin's `MATCH_WINDOW_OPEN`/`CLOSE` markers and renames the covering `auto_*.dem` files to canonical match-id names (`<matchtype>_<match_id>-<ALIAS>(_h1|_h2)-<hltv_ts>-<map>.dem`; overtime rounds carry no half marker) for the demo portal. A nightly organizer then moves renamed demos into per-server, per-type directories.
  ⚠️ When auditing what it renamed, match demos to matches by map and time, never by `match_id` alone: a false start is re-issued under a new id, so one match can carry two.
- **Windows with no CLOSE** (September 2026) — a cancelled second half or a force-reset used to leave the window open until it was abandoned and the demo swept unrenamed. Now a different match opening on the same HLTV port bounds the orphaned window and it is renamed through the normal path, and a window nothing bounds is force-flushed with only the recording that was live at its open. Both produce a name with no half marker. From plugin 1.8.0 the abort CLOSE line makes this the fallback instead of the usual path.
- **Wedge guards** (2026-08-28) — the SSH library's timeouts cover the handshake only, so a half-open connection could block the single-threaded poll loop indefinitely while systemd still reported the unit active. The renamer now sets an SSH keepalive and per-operation timeouts, drops a session on any non-benign error, and records in its state file a per-host stamp of the last poll that read all of that host's ports. The data-server health check alerts on that stamp, because a loop that iterates while every read fails still looks alive. The cleanup sweep refuses to run while the renamer service is down.
- **Retention** — unmatched `auto_*.dem` churn is swept on a short age threshold; renamed match demos follow a per-type retention policy in which official match demos are kept and scrim/12man demos age out soonest.

</details>

<details>
<summary><b>Data server components & pairing</b></summary>

- **HLTV API Service** (`hltv-api.py`) — small authenticated HTTP service on the data server (header `X-Auth-Key`, compared with `hmac.compare_digest`; it refuses to start with an empty key). It exposes per-instance `GET /hltv/<port>/state` (writes `status` to the instance's command pipe, then parses the journal for the fresh recording line), `POST /hltv/<port>/restart`, `POST /hltv/<port>/command`, and an unauthenticated `/health`. Commands reach each HLTV instance's stdin through per-instance FIFO pipes. The deployed file holds the live key and cannot be committed, so `check-hltv-api-drift.py` compares it against the tracked `hltv-api.py.example` with secret-shaped assignments normalised on both sides; since October 2026 it runs on a schedule and posts on drift, on "could not look", and on a redaction failure. `hltv-restart-all.sh` does not restart this service; a change to it needs its own `systemctl restart hltv-api`.
- **HLTV proxies** — one per game instance, all hosted on the data server: 24 HLTV instances paired 1:1 with the 24 game servers (five each for Atlanta, Dallas, Denver, New York; four for Chicago). Ports follow a fixed sequential mapping from game instance to HLTV instance.
- **Scheduled restarts** — all HLTV instances restart twice daily (`hltv-restart.timer`, a systemd timer, not cron). `hltv-restart-all.sh` waits a settle interval and checks each unit is still active, then waits for each proxy to log a connect line after its own start, since a proxy can come up, bind, and never reach its game server. A clean run is silent; a run posts when something failed, and once more for the all-clear after a failure.
- **Liveness between restarts** — `ktp-hltv-liveness` (systemd timer) checks that each proxy's port is actually bound, not what systemd reports, and that a bound proxy's newest demo is still being written. It alerts after two consecutive failures and re-alerts periodically while the fault lasts. The wrapper that runs each proxy exits when the proxy never binds, so the unit fails visibly instead of sitting active around a dead binary.

#### Configuration (hltv_recorder.ini)

Read from `addons/ktpamx/configs/hltv_recorder.ini` through `get_configsdir()`; a copy anywhere else is never read.

```ini
; HLTV Recorder Configuration
hltv_enabled = 1
hltv_api_url = http://<DATA_SERVER_IP>:8087
hltv_api_key = YOUR_API_KEY_HERE
hltv_port = 27020
; Uppercase fleet alias (1.7.0+): drives the portal path and demo name shown in chat
hltv_friendly = ATL1
```

#### Notable fixes

- 1.8.0 (cut 2026-11-25) — `MATCH_WINDOW_CLOSE` on `ktp_match_aborted`, and the build against `ktp_matchhandler.inc` (both described above). Against a KTPMatchHandler older than 0.10.188 the forward never fires and behaviour is unchanged.
- 1.7.4 (fleet 2026-09-29) — no source change: a rebuild against KTPAMXX's `ktp_discord.inc`, which latches `ktp_discord_prewarm()` to once per process. The previous build sent a `GET /health` to the Discord relay on every map change, and those requests absorbed the relay's scale-from-zero cold start, logged curl timeouts, and could cost real embeds sent in the same window. It took a new version label because the bytes changed.
- 1.7.3 — Demo-portal links in chat repointed to the `fastdl.ktpdod.com/demos` domain (part of the ktpdod.com migration); cosmetic only
- 1.7.2 — `.hltvrestart`'s delayed confirmation message re-verifies the requesting admin by SteamID at callback time; player slots recycle, so a disconnect inside the 30s window could previously print the confirmation to whoever now held the slot. The restart outcome is logged unconditionally either way.
- 1.7.1 — documentation rewritten for the 1.7.0 architecture plus review-driven hardening.

</details>

---

#### KTPHLTVKicker (DEFUNCT)

> **Note:** This project has been replaced by scheduled HLTV restarts via systemd timers.
> HLTV instances now restart at 3AM/11AM EST, which clears any stale connections.

**Repository:** [github.com/afraznein/KTPHLTVKicker](https://github.com/afraznein/KTPHLTVKicker)
**Version:** 5.9 (final)
**Status:** DEFUNCT

---

### Fleet Topology & Server Platform

#### The fleet at a glance

24 game instances across five locations, plus one data server:

| Location | Host class | Game instances | Notes |
|----------|-----------|----------------|-------|
| Atlanta | Bare metal (4-core/8-thread Xeon) | 5 | CPU-isolated, per-instance pinned |
| Dallas | Bare metal (4-core/8-thread Xeon) | 5 | CPU-isolated, per-instance pinned |
| Denver | Bare metal (4-core/8-thread Xeon) | 5 | CPU-isolated, per-instance pinned |
| New York | Bare metal (4-core/8-thread Xeon) | 5 | CPU-isolated, per-instance pinned |
| Chicago | KVM VPS (4 dedicated vCPUs, no SMT exposed) | 4 | One instance per vCPU with no isolated cores, so one instance shares its vCPU with system housekeeping; the 5th instance was removed 2026-07 because 4 vCPUs can't host 5 instances without contention |
| Data server | VPS | — | MySQL, HLStatsX daemon, 24 HLTV proxies (one per game instance), FastDL (nginx), FileDistributor, the match-report pipeline, admin-tier services, and the self-hosted CI runners |

The data server carries more than its name suggests, and one consequence is easy to miss: fleet CI executes on a production host, so a change to a self-hosted workflow is a production change (see Testing tiers).

Docs and config examples use placeholders (`<ATL_BM_GAME_IP>`, `<DATA_SERVER_IP>`, ...), and the real inventory lives in gitignored operator files. The fleet-automation scripts under `scripts/` and `monitoring/` are the exception: their host tables still carry literal addresses, because a token there would stop them running. So this repo does not hide where the fleet lives — treat every host address in it as public, and rely on credentials, key-only SSH and firewall scope rather than on the addresses being unknown.

#### LinuxGSM multi-instance layout

Each game instance is an independent LinuxGSM installation in its own directory (`~/dod-27015` ... `~/dod-27019`, executables `dodserver`, `dodserver2`, ...). Two layout facts matter more than they look:

- **Config precedence** — LinuxGSM loads `_default.cfg` → `common.cfg` → `dodserver.cfg` → `dodserverN.cfg`, later overriding earlier, and instance configs must live in the shared `dodserver/` config directory (not a per-instance one). Fleet-wide settings go in `common.cfg`; only port/IP/start-parameter deltas go per-instance.
- **`ip=` must be set explicitly** in each instance config — without it LinuxGSM's monitor probes `127.0.0.1`, concludes the server is down, and "helpfully" restarts it mid-match.

Two LinuxGSM bugs are permanently patched on every host (and re-applied by provisioning): the monitor's "old type tmux session" false positive (substring match on the tmux invocation kills healthy new-style sessions) and the `-monitoring.lock` lifecycle gap (out-of-flow start paths leave no lockfile, so the monitor treats a running server as intentionally stopped; the restart script recreates the lockfile after every start). A third monitor failure mode has its own wrapper: `monitoring/monitor-guard/ktp-monitor-guard.sh` replaces the bare per-minute `monitor` cron line and skips the tick when the instance's bind address is not assigned to any interface, its interface has no carrier, or there is no default route. Without it, a few minutes of lost link makes the monitor restart every instance into a network it cannot bind. A hung server on a healthy host is still restarted exactly as before.

#### CPU placement

On the bare metals, logical CPUs 2-7 are isolated (`isolcpus` / `nohz_full` / `rcu_nocbs`, the expected flags in `provision/expected-cmdline.conf`) and instances pin one logical CPU each, with NIC IRQs steered to the two housekeeping CPUs. Four cores and eight hyperthreads cannot give five instances an exclusive physical core, so placement is a policy, not just a config: the instance that owns the only clean exclusive core hosts the highest-stakes match on the host, and the two instances that share one physical core don't host simultaneous matches. Game processes run SCHED_FIFO, and a systemd timer (`ktp-chrt.timer`) re-applies both the scheduling class and the CPU affinity, so a restarted instance can't silently fall back to normal priority on a housekeeping CPU. The VPS has no sibling pairs and no isolated cores, so the placement policy applies to the bare metals only.

#### Data-server pipeline topology

```
game host (per instance)                     data server
─────────────────────────                    ───────────────────────────────
engine log (UDP logaddress)  ─────────────►  HLStatsX daemon ──► MySQL
console/AMXX logs (on disk)  ── 5-min pull ► telemetry aggregator ──► MySQL
HLTV connect (spectator)     ◄────────────►  HLTV proxy (1:1 pairing)
                                             └─ records auto_*.dem continuously
plugin log markers           ── log tail ──► hltv-demo-renamer ──► canonical .dem
sv_downloadurl (https)       ◄──────────────  FastDL (nginx; engine prepends dod/
                                              to every requested asset path)
plugin HTTP (curl module)    ─────────────►  Discord Relay (Cloud Run) ─► Discord
```

Everything that crosses from a game host to the data server is UDP or asynchronous pull — nothing on this diagram can stall a game frame if the data server is slow. That invariant is enforced on purpose, and it drove the async log-writer work: the one synchronous path that *did* exist (the engine's own log-file append to local disk) turned out to be the fleet's worst frame-stall source.

`sv_downloadurl` is an HTTPS URL on a DNS name, uniform on every instance since the 2026-09-09 rollout; before that it was a literal address over HTTP. The GoldSrc client follows the HTTPS URL, and moving FastDL to another host is now a DNS change instead of a config push to 24 instances. Assets live under the docroot's `dod/` directory because the engine prepends `dod/` to every request: a file one level too high exists on disk and 404s for every client ([`docs/MAP_DEPLOY.md`](MAP_DEPLOY.md)).

Configs and maps reach the instances through KTPFileDistributor, which watches a distribution tree on the data server and pushes any created or changed file to every instance. It is event-driven and never reconciles: there is no startup sync and no periodic compare. Two audits cover that gap from outside. `scripts/audit-distribute-drift.py` compares the tree against what the instances hold at file level, and `scripts/audit-config-key-drift.py` names any config key present on the fleet that is in no source file, which is the shape of a setting made directly on the instances that the next push from the source would silently revert ([`docs/runbooks/DISTRIBUTE_DRIFT.md`](runbooks/DISTRIBUTE_DRIFT.md), [`CONFIG_KEY_DRIFT.md`](runbooks/CONFIG_KEY_DRIFT.md)).

#### Netcode & performance engineering

The fleet's performance work through 2026 reads as one continuing investigation: *make a 1000Hz GoldSrc server actually deliver 1000 ticks, and make every departure from that attributable.*

1. **Get off shared CPUs (Feb).** GoldSrc at 1000Hz is uniquely sensitive to CPU steal — 20ms of steal is 20 lost ticks. VPS hosting was replaced with bare metal, then CPU isolation, IRQ steering, per-instance pinning, and SCHED_FIFO eliminated OS-scheduling stalls (measured: 9,445 → 0).
2. **Stop running plugins in an interpreter (Mar-Apr).** The AMX JIT had been disabled since the fork; re-enabling it (and later discovering the `debug` flag in `plugins.ini` silently disables JIT per plugin) cut worst-case plugin spikes by ~91%.
3. **Make the engine tell on itself (Feb-Jun).** The in-engine frame profiler grew from 6-phase interval summaries to on-the-spike-frame attribution: physics sub-phases, per-entity worst-think, per-sink I/O timing, page-fault deltas. Every later root cause was found by this telemetry, not by guessing.
4. **Reach true 1000fps (May).** The absolute-time frame grid (`-absgrid`) plus a counterintuitive `sys_ticrate 1500` (the frame gate rejects fewer boundary frames when its threshold sits below the loop's actual cadence) took the fleet from ~975 to ~999 fps at no measurable CPU increase, replacing a 100%-CPU busy-wait experiment.
5. **Fix lag compensation (Jun).** `sv_unlagsamples 20` rested on a wrong model of the client frame buffer (it advances per client packet, not per server frame); one ping spike could silently zero compensation. Fleet runs the engine default of 1, validated by purpose-built engine telemetry before the instrumentation was retired.
6. **Kill the frame-stall class (Jun-Jul).** Spike telemetry attributed 50-167ms stalls to synchronous log writes blocking on SSD journal commits — not to the game DLL entity code the first analysis blamed. Async log writers in both the engine (.927) and KTPAMXX (2.7.19) ended the class outright; the telemetry that found it now verifies its absence.
7. **Tune the platform underneath (ongoing).** 25MB UDP buffers, conntrack bypass for game ports, RT throttling off, timer migration off, THP `never`, soft-lockup watchdog off on isolated cores, chrony for clock discipline. Each setting is persisted and drift-audited weekly.

Client-facing netcode policy (rate/updaterate/interp bounds and the reasoning) is documented separately in [`docs/netcode/`](netcode/) and enforced by KTPCvarChecker.

---

#### Fleet Monitoring & Operations

Monitoring is deliberately in-house: **Netdata was retired fleet-wide 2026-07-02** after its plugin collection was found burning significant CPU on a housekeeping core that shares hardware with a game instance. The replacement is a small set of purpose-built scripts, all in this repo:

| Component | Cadence | What it does |
|-----------|---------|--------------|
| `ktp-fleet-health.sh` | 1-min cron, each game host | Counts running `hlds_linux` processes vs expected; one Discord alert on degrade (3-min debounce), one on recovery. Also alerts when the LinuxGSM monitor cron is not armed (with a grace window for the nightly restart, which strips it on purpose) and when a watched disk crosses its usage or inode threshold. Posts direct to a webhook, not via the relay, so relay outages can't mask alerts |
| KTPCrashReporter | inotify, each game host | Turns kernel core dumps into Discord embeds with backtraces (see Admin Infrastructure below) |
| `ktp-data-server-health.sh` | hourly cron, data server | Critical services, timers, HLTV coverage, disks, and a growing set of work-done checks. Alerts on state transitions only, ages a fault from when it broke, and keeps a run ledger of how each of its own runs ended |
| `ktp-systemd-alert` | `OnFailure=` on critical units | Posts the failed unit's journal tail at the moment of failure, and appends it to a log first, because the journal's retention is shorter than a weekly unit's period |
| `ktp-hltv-liveness.sh` | 5-min timer, data server | Checks that each bound HLTV proxy is actually recording, not only that its port is bound and its unit active |
| Telemetry aggregation | 5-min cycle, data server | Pulls engine-emitted `[KTP_PROFILE]` / `[KTP_SPIKE*]` lines and the engine's network telemetry records from fleet logs into MySQL |
| `ktp-perf-rollup` | daily cron | Per-host FPS and spike-rate digests against trailing baselines, with both statistical (σ-breach) and absolute-ceiling alert gates so a slowly degrading host can't hide inside its own worsening baseline |
| `ktp-soak-verify` | cron, after the nightly restart and after match day | Runs suites of checks and posts only when something needs attention. The `post-restart` suite runs `ktp-verify-deploy --check-runtime` across the fleet |
| Fleet drift audit | weekly GitHub Actions workflow (`fleet-audit.yml`) | Compares live sysctl, binary checksums, kernel cmdline, timers, and rc.local against declarative expected-state files in `provision/`. It was a root cron until 2026-09; that cron ran from a checkout that never pulled, so a check merged to `main` was not a check that ran. The workflow checks out the reviewed commit on every run, and redacts the collected text by shape before anything is published, because the repository is public |
| Wave sweep (`ktp-wave-ledger.py sweep`) | scheduled | Read-only whole-fleet read of every pinned artifact and every staged `.new`, compared against the fleet version table (see the deploy pipeline below) |
| Tier-2 heartbeat + stack-drift tripwire | 6-h cron | Alerts if the integration-test runner dies, and if the runner's stack drifts from the fleet reference instance — a green test suite certifying a stale stack is worse than a red one. Three comparisons, because one invariant does not fit every artifact: stack binaries and the strictly mirrored plugins by md5; test-mode plugins by declared version, directionally (a runner ahead of the fleet is a pre-activation gate, not drift); and configs by md5, enumerated from the fleet minus a named runner-local allowlist. Each mismatch is reported with how long it has been drifting |

**Alert on work done, not process state.** A hung process reads as `active`: `systemctl is-active`, `Restart=on-failure` and `OnFailure=` all key on an exit that a wedged process never makes. The demo renamer once sat wedged for two days while listed as a critical service, and unrenamed demos aged into the cleanup sweep. The checks added since follow one rule: watch the artifact the job produces (a state file's age, the newest recording, a dated run record), and give every watcher a way to say it stopped, because a watcher that dies produces the same output as a quiet estate. `docs/runbooks/ALERT_COVERAGE.md` lists what is watched and what is not, and `docs/runbooks/UNIT_RUN_RECORDS.md` describes the per-run record convention for scheduled units.

**Alert routing.** `scripts/ktp_alert_routing.py` and its shell twin `ktp-alert-routing.sh` are the one place that decides an alert's channel, glyph and colour ([`docs/runbooks/ALERT_ROUTING.md`](runbooks/ALERT_ROUTING.md)). Producers used to carry their own colour constants and channel defaults, and had drifted apart in both.

**Nightly restarts and staged deploys.** Every game host restarts at 03:00 ET (Discord-notified). Between stop and start, `ktp-scheduled-restart.sh` swaps any staged `<file>.new` binaries into place — engine binaries, the KTPAMXX core, modules, and `.amxx` plugins. The swap glob list is explicit, not recursive; a new deploy path requires editing the script. The details baked in are each a past incident:

- `chmod +x` after every swap. An SFTP-uploaded file otherwise arrives without the execute bit and takes the fleet down at 03:00, which happened once.
- A swap failure is escalated without aborting the start. A down server is worse than a partially applied wave, so the servers still start, but the Discord status is forced off green, every unswapped file is named, and the script exits non-zero. A failed `mv` leaves its `.new` in place, which `ktp-verify-post-swap.sh` re-derives the same globs to find the morning after.
- A post-start assert that `ktp_extension_loaded >= 1`, sent to each server's console and read back from its console log, so a server that silently degraded to vanilla HLDS is caught at restart time rather than by a confused player.
- The per-minute monitor cron is stripped for the duration and restored from a backup kept in a persistent state directory, not `/tmp`. An EXIT trap does not fire on power loss, so a reboot inside the restart window used to leave the crontab stripped with its only backup gone.
- A sweep of both log trees of every instance for the KTPAMXXCurl stale-socket-map message, with a positive control per tree. A tree whose control matches nothing was not read and is reported as blind, never as clean. This finding changes the embed's colour but not the exit code, because it says nothing about whether the restart worked.

The tracked copy is `scripts/ktp-scheduled-restart.sh.example`; `deploy-restart-script.py` refuses to ship a working copy that has drifted from it outside an allowlist of per-host keys.

**Deploy discipline.** One change class per nightly — an engine cut never ships the same night as a plugin wave, so a 03:00 core or load failure has exactly one suspect. Activations never land on a Sunday, the league's match day. Post-activation verification checks binary checksums on all 24 instances, absence of leftover `.new` files, and absence of fresh core dumps in the crash-dump directory. The staging tool enforces the first two rules rather than leaving them to a checklist (see the deploy pipeline below).

**Host tuning (summary).** All hosts run a lowlatency kernel with per-instance CPU pinning, and the bare metals add CPU isolation (`isolcpus`/`nohz_full`/`rcu_nocbs`; the VPS has too few vCPUs to isolate any). Every host also has SCHED_FIFO scheduling, 25MB UDP buffers, conntrack bypass for game traffic, and disabled RT throttling. Two additions from mid-2026: transparent hugepages forced to `never` (khugepaged compaction stalls; HLDS gets no THP benefit) and the soft-lockup watchdog disabled on isolated cores (`kernel.watchdog = 0`) — both persisted so reboots can't revert them. The game hosts' GRUB config ranks lowlatency kernels by flavour (`GRUB_FLAVOUR_ORDER`), because Ubuntu sorts by version first and a generic kernel published ahead of its lowlatency twin otherwise becomes the default entry ([`docs/runbooks/GRUB_DEFAULT_KERNEL.md`](runbooks/GRUB_DEFAULT_KERNEL.md)). Provisioning is automated in `provision/` (`provision-gameserver.sh`, `clone-ktp-stack.sh.example`, `lan-deploy.sh`).

---

### Build & Release Engineering

#### Per-project build systems

The stack spans four build systems; each repo keeps its own entry point:

| Project | Build system | Entry point | Artifact |
|---------|-------------|-------------|----------|
| KTPReHLDS | CMake | `build_linux.sh` | `engine_i486.so` (+ `hlds_linux`) |
| KTPAMXX | AMBuild (Python) | `build_linux.sh` | `ktpamx_i386.so` + modules (incl. `dodx_ktp_i386.so`) + `amxxpc` compiler |
| KTPReAPI | CMake | `build_linux.sh` | `reapi_ktp_i386.so` |
| KTPAmxxCurl | CMake | `build_linux.sh` | `amxxcurl_ktp_i386.so` (vendored libcurl + asio, statically linked) |
| Pawn plugins | `amxxpc` (from KTPAMXX) | per-repo `compile.sh` | `<Plugin>.amxx` |

All native code is 32-bit x86 (GoldSrc is a 32-bit engine), compiled on Ubuntu 22.04 for glibc backward compatibility with the 24.04 fleet, with `-march=ivybridge -flto` tuned to the oldest fleet CPU. Plugin `compile.sh` scripts inject the git SHA and a UTC build timestamp into each binary via a generated include, which is what `rcon amx_ktp_versions` reports at runtime.

#### Version identity: the checksum, never the banner

Console banners and version strings are untrustworthy for deploy verification, so the rule is absolute — **a deployment is verified by binary checksum against the shipped artifact, never by version banner**:

- ReHLDS generates its banner build number from the git commit count at build time, which drifts from the CHANGELOG version by design.
- ReAPI's self-reported module version was a hardcoded string that sat seven releases stale (its version-generation build step had been silently broken since 2025), so a binary can *confidently report a version it is not*.
- The KTPAMXX core and the DODX module build from one repo, ship as separate artifacts and can legitimately run different versions, so "the KTPAMXX version" is not one number. Name the artifact, never the repo.

The checksum survives all of these failure shapes; strings do not. The version *is* readable out of a compiled `.amxx` by inflating its container (`scripts/amxx_version.py`), and the tooling uses that where a directional comparison is the point, but it cannot distinguish two builds of the same version.

Whether an artifact can be rebuilt to the same bytes depends on its class, and treating them alike in either direction is a mistake:

- **A plugin built by its own repo's `compile.sh`** bakes the git SHA and a per-minute UTC build timestamp. A rebuild in a later minute has a different checksum even from the same commit.
- **The C++ side** (engine, core, modules) bakes a build id and `__DATE__`/`__TIME__`. Same outcome.
- **KTPAMXX's in-tree plugins** (`stats_logging`, `admin`) bake neither, so a rebuild from the same commit is byte-identical, but only with the same `amxxpc` compiler and include layout, and no commit pins the compiler.

Corollaries that are treated as hard rules: commit before you build (build scripts bake the SHA and a `-dirty` marker), never rebuild an artifact after its checksum has been reviewed (a different base is a re-cut with a fresh review), and record the source commit at stage time, because for the first two classes it cannot be recovered afterwards by rebuilding and comparing. The fleet keeps no rollback copies and the nightly swap is `mv -f`, so for those classes the running build is the only copy of itself that exists until someone pulls it.

#### The deploy pipeline: compile → stage → `.new` → nightly swap → verify

Nothing deploys to a live server directly, and nothing restarts one. Binaries and plugins reach the fleet as a *wave*:

1. **Build** the artifact from a committed tree; record its checksum and the commit it was built from.
2. **Stage** it next to its production target as `<filename>.new` (e.g. `engine_i486.so.new`) on every instance with `scripts/stage-wave.py`.
3. **Nightly swap** — the 03:00 ET restart script, between its stop and start phases, swaps staged files into place. A `.new` whose checksum disagrees with its line in the instance's staged manifest (`serverfiles/.ktp-staged.md5`, written by `stage-wave.py`) is refused and reported as a swap failure; with no manifest, or no line, it swaps unchecked and the log says so. The check exists only on hosts running the current restart script, so the manifest protects nothing until that script is deployed fleet-wide. Hand-staging a file with `deploy-to-fleet.py` over a `.new` that `stage-wave.py` staged leaves the wave's manifest line in place, so the swap refuses the hand-staged file: it fails safe, and is reported as a swap failure. Unstage the wave first. The glob list is explicit and non-recursive (`serverfiles/*.new`, `ktpamx/dlls/*.new`, `ktpamx/modules/*.new`, `ktpamx/plugins/*.new`); a new deploy path requires editing the script, on purpose. This is the only activation path: extension mode does not reload plugins on map change.
4. **Verify** the morning after with `scripts/ktp-verify-deploy.py`, then reconcile the wave in the ledger.

**`stage-wave.py` is the gate, not a copy tool.** It wraps the per-instance push in `deploy-to-fleet.py` and refuses to stage unless each of these holds. Every one replaced a step that used to depend on someone remembering it:

| Gate | Flag | What it refuses |
|------|------|-----------------|
| Attribution | (always; `--allow-existing-new` to stack deliberately) | Staging while any `.new` already sits in the swap globs. The nightly swap is indiscriminate, so a leftover from another change would activate alongside this one. It runs once, before anything is staged, so a multi-artifact wave passes every `-f`/`--expect` pair in one invocation |
| Reviewed build | `--expect <basename>=<md5>` | An artifact whose local checksum is not the one that was reviewed |
| Runner | `--expect-runner <basename>=<md5>` | A test-mode plugin wave when the Tier-2 runner does not already hold the matching test build |
| Rollback copy | `--pull-live DIR` | Proceeding if the live counterpart of any artifact cannot be downloaded and checksum-verified from every target first. A live file that is absent is fatal too: "nothing to back up" and "looked in the wrong place" must not be indistinguishable |
| Row flip | (always; `--allow-unreconciled`) | A new wave while an earlier one has activated and the fleet version table still names the build it replaced |
| Build base | `--base <basename>=[owner/repo@]<sha>` | A wave with no recorded source commit (`--allow-missing-base` writes `NOT RECORDED` rather than leaving the field blank) |
| Activation day | (always; `--emergency "<reason>"`) | A wave whose next 03:00 activation falls on a Sunday. The reason is written into the ledger, and the override is the operator's call |
| Swap window | (always; `--allow-swap-window`) | Staging or unstaging between 02:50 and 03:15 ET, where the run can land on either side of the swap and the ledger's activation date is a day wrong |
| Native resolution | (`.amxx` only; `--allow-native NAME`, `--allow-unresolved-natives`) | A plugin that references a native the fielded modules do not export. AMXX resolves the natives table at load, so one missing name fails the whole plugin and nothing on the host reports it. A name the module strings miss (the linker can tail-merge `strtolower` into `mb_strtolower`) is looked up in the modules' native registration tables before it is reported. `--allow-native NAME` lets one name through and records it in the ledger; the blanket skip is correct only when the module half is in the same wave, and is recorded too |
| Module dependency | (plugins in `MODULE_DEPENDENCIES`; `--allow-module-mismatch "<reason>"`) | A plugin build onto any instance that will not run an approved build of the module it depends on after the swap (the live module, or one staged in the same invocation). KTPMatchHandler 0.10.192 and later turn TLS verification on and need the KTPAMXXCurl 1.4.0 module; on an older module every Discord and AC call fails with code 77. The same holds for any plugin built against the `ktp_discord.inc` that verifies the relay's certificate (KTPHLTVRecorder, KTPCvarChecker, KTPFileChecker, KTPAdminAudit and any later consumer): those plugins' versions do not say which include they were built with, so the gate looks for the include's TLS helper, `ktp_discord_curl_tls`, in the plugin's debug symbols. A plugin that calls curl but has no readable debug symbols is refused, because the gate cannot tell. The native gate cannot catch this, because the natives resolve on the old module too. The refusal names each instance; the override's reason is written into the ledger |
| Dropped natives | (AMXX-tree `.so` only; `--allow-dropped-natives "<reason>"`) | A module that no longer exports a native some live plugin on a target instance calls. It reads every target's plugins and modules, judges a plugin staged in the same wave by its incoming build, and names plugin, native, outgoing module and instance. The reason is written into the ledger |

`--hosts` and `--ports` narrow a stage to named instances for a soak; every gate and the verify scope to the same set, and the output says `NOT A FLEET WAVE`. `--preflight-only` runs the attribution gate and exits. Each upload lands under `<name>.new.partial`, which no swap glob matches, and is renamed to `.new` only once its checksum matches. After staging, the tool mode-matches each `.new` to the file it will replace, writes each instance's staged manifest and prints the morning-after verification command. A stage that fails on any instance removes the `.new` files it did land (only those carrying this wave's checksum) and confirms they are gone; when it cannot confirm that, or the stage ran with `--allow-existing-new`, it records a PARTIAL wave in the ledger naming the instances that will activate. `--unstage WAVE_ID --reason "..."` removes a recorded wave's `.new` files by checksum, confirms none remain, and records the wave as cancelled.

**The wave ledger (`scripts/ktp-wave-ledger.py`).** `stage-wave.py` records each wave at stage time: artifact, checksum, build base, targets, who staged it. The ledger lives outside the repository because it is operator state. Its subcommands:

- `status` lists pending waves; `check` gates on the version table alone (and marks a satisfied wave reconciled unless `--no-clear` is passed).
- `reconcile` reads the fleet, then gates on the table. The unit is the restart, not the wave: the swap activates every staged `.new` including ones no wave recorded, so it reads every pinned artifact and every staged `.new` on every instance and names what it finds (`UNLEDGERED_LIVE`, `LIVE_NOT_ON_ROW`, `ROW_NOT_LIVE`, `NOT_UNIFORM`, `STAGED_UNLEDGERED`). The row must *claim* the build as live; a checksum appearing elsewhere on the row does not satisfy the gate.
- `sweep` is the same whole-fleet read and marks nothing. No timer runs it; `scripts/ktp-wave-sweep.py` runs it by hand from the workstation.
- `cancel WAVE_ID --reason` resolves a wave that was unstaged before its swap. It reads the fleet and refuses unless the artifact is not live and no matching `.new` remains.
- `repin-expected [--write]` re-pins `provision/expected-binaries.conf`, the weekly audit's baseline, to what the whole fleet uniformly runs; `reconcile` and `sweep` report a stale pin as `EXPECTED_STALE`.
- `record` writes an entry by hand for a stage that bypassed the tool.

**The freshness guard (`scripts/ktp_script_freshness.py`).** A stale checkout is the failure this tooling cannot see from the inside: an old copy of the stager parses its arguments, stages, verifies and prints a clean result, and every gate added since simply does not run. Each fleet-writing script therefore calls `require_current()` first, which asks git whether the executing file and the siblings it loads differ from `origin/main`, fetching at run time. It fails closed with exit 3 on drift, no checkout, a path missing from the ref, a failed git call, or a failed fetch on an otherwise clean copy. Run fleet scripts from a checkout that *is* `origin/main` (a detached worktree works); a copy extracted to a temp path has no provenance and is refused. An installed copy outside any checkout is judged through its deploy-manifest row instead: untouched since install, and its bytes a committed version of the source path. A copy that is merely behind runs and is named as behind; a copy that was edited refuses. `KTP_FRESHNESS_BYPASS` exists, takes a reason, and prints the whole refusal anyway.

**Running it.** `scripts/run-fleet-script.py <script> [args...]` is the supported way to invoke the fleet scripts from a workstation: it resolves the fleet credential into the child's environment only, wires in the version table, and never forwards the guard's override variables. `scripts/ktp-deploy.py` is the equivalent wrapper for a shared deploy host (an exclusive lock, a shared checkout re-proved at `origin/main` on every run, one ledger, the deployer's name on every entry); its host-side install is described in [`docs/runbooks/SHARED_STAGE_WAVE.md`](runbooks/SHARED_STAGE_WAVE.md).

**One change class per nightly.** An engine cut never activates the same night as a plugin wave. The rule buys attribution: a 03:00 core or a failed plugin load has exactly one suspect, instead of a morning spent bisecting a live fleet.

**Post-activation verify.** `ktp-verify-deploy.py` takes one instance as the reference and compares every other instance's plugins, modules and core against it by checksum (`--scope`, `--include-engine` for the engine binaries), and reports any `.new` still present. Three things about its verdict are easy to read wrongly:

- It answers *uniformity*, not *correctness*. A reference that also failed to swap reads GREEN fleet-wide on the old build. `--check-runtime` adds each instance's loaded plugin versions over rcon (`amx_ktp_versions`), which catches "right file on disk, previous build still loaded", but that comparison is against the reference too. The checksum against the reviewed artifact is the absolute answer.
- A deliberately staged `.new` reads RED, because a fresh stage and a failed swap are the same shape on disk. Read the ledger before believing a RED whose only cause is staged files.
- Exit 0 and 1 are verdicts about the fleet. 2 means the reference was unreachable, 3 is the freshness guard's refusal, and 4 is a refusal before starting because a credential is not configured. A run that contacted no host must not look like a run that found drift.

The same morning: zero fresh core dumps in the crash-dump directory (checked where cores actually land — the system temp dir, not the game trees — and excluding the crash reporter's `.bt`/`.reported` sidecars, which match the same glob), `ktp_extension_loaded >= 1` on every instance, and no new warning classes in the logs. Then flip the fleet version table's row and `reconcile`. The nightly `ktp-soak-verify --suite post-restart` cron runs the verify with `--check-runtime` on its own and posts only when it is not green.

**Scripts are deployed differently from binaries.** Nothing in a system script directory is put there by a wave. `scripts/ktp-install` installs a file as the exact git blob from a named commit and appends a row to an append-only deploy manifest, so an installed file's checksum identifies its commit ([`docs/DEPLOY_MANIFEST.md`](DEPLOY_MANIFEST.md)). `--report` answers "untouched since install"; `--report --against-ref REF` answers the different question "is this what the ref holds", and `--plan` emits the install steps a stale report implies. `--record-only` writes the row for a file that is already correct, after hashing it against the blob. `scripts/ktp-ci-install` lets CI install only the paths on a reviewed allowlist (`config/ci-install-allowlist.tsv`), from a mirror it checks against the repository tip, and refuses anything off the list, unrecorded, hand-edited or symlinked ([`docs/runbooks/CI_INSTALL_ALLOWLIST.md`](runbooks/CI_INSTALL_ALLOWLIST.md)).

Rollback design prefers cvars over binaries: risky engine changes ship behind a runtime switch (`ktp_log_async 0`, `ktp_userinfo_hook 0`) whose off branch is the exact pre-change code path, so rollback is a console command instead of a binary swap and another nightly.

#### Testing tiers

| Tier | What | Where |
|------|------|-------|
| Tier 1 | Config parse and assertion tests, the unit suite over `scripts/`, the lan-web tests, a value-based secret scan, and a reusable smoke workflow (`smoke-callable.yml`) that boots the stack with the change under test and asserts it loaded | GitHub-hosted runners, on push and pull request |
| Lane B | A deterministic corpus replay (committed log corpora driven through an ephemeral MySQL and compared exactly) and a bot-backed end-to-end match that exercises the stats capture path | GitHub-hosted runners |
| Tier 2 | Integration suite that boots a **real `hlds_linux`** carrying a mirror of the fleet's exact module stack, drives it (map changes, match flow, mock Discord relay, mock HLTV API), and asserts on console/log output | Self-hosted runner on the data server (`[self-hosted, ktp-tier2]`) |
| Tier 3 | Production telemetry (profiler aggregation, spike digests, baselines) and the scheduled soak suites — the "test" that runs on real traffic | Data server crons and timers |

Tier 2's central invariant is fleet parity: its stack must match a fleet reference instance, enforced by the drift tripwire in the 6-hour heartbeat. The runner is re-synced deliberately after each verified fleet wave with `scripts/sync-runner-stack.py` (which imports its file set from the drift checker, refuses to run during a test run, and writes nothing without `--apply`) — never automatically — because a green suite certifying a stale stack is the worst failure mode a test tier has. The test-mode plugins are a different binary from what ships: `scripts/stage-runner.py` stages them on the runner, the workflow compiles the reviewed KTPMatchHandler from a pinned commit and refuses any other tree, and a test in every run compares the runner's stage manifest against its disk. Tier 2 runs on pull requests, on push to `main`, nightly, and on dispatch as a pre-activation gate for a named plugin version.

The self-hosted runners are split by privilege, because the repository is public and a pull request runs the workflow file from its own branch:

- The **tier-2 runner** is the only one a pull request reaches. It runs as an unprivileged account, its job's first step fails if it finds itself running as uid 0, and fork pull requests do not run on it.
- The **ops runner** (`ktp-ops`) carries the jobs that need root: the weekly fleet audit's collection step and gated match-report regeneration. No pull-request workflow names it; its triggers are schedule and manual dispatch only.
- The **install runner** (`ktp-ci-install`) is unprivileged and can do one thing with privilege: run `ktp-ci-install` through one generated sudoers rule per allowlisted path.

Two PR-level checks sit alongside the tiers. A workstream check (`coordination-check.yml`, reusable across the component repos) requires each pull request to declare the workstream it belongs to and validates that against a shared coordination record. An analytics schema check fails a pull request that changes analytics output without either bumping the schema version or stating that stored values do not change. `scripts/check-pr-required-contexts.py` compares a PR's required checks against what actually reported for its head commit, because a required check that never ran and one that failed look the same on the PR page.

Lessons baked into the suites: mocks must speak the protocol production speaks (the HTTP/1.0 mock relay that could never exercise connection reuse); a new regression test must be watched failing on the buggy build before its pass is trusted; a build step that swallows a compiler failure produces a green image missing the plugin, so the shipped plugin set is verified against the manifest that loads it; and a guard that locates code by text must blank comments first (`tests/source_anchors.py`), or prose about the code can satisfy a test of the code.

---

### Admin Infrastructure (added April 2026)

Four components launched April 2026 forming a separate admin/ops tier that runs alongside the game stack. The first three (KTPAntiCheat, KTPAdminBot, KTPProfileAggregator) live in private repos — see their respective in-repo documentation for design and implementation specifics. The fourth (KTPCrashReporter) ships in-tree under `monitoring/crashreporter/` since it's a thin gdb wrapper with no IP worth siloing.

**Friendly-alias convention.** Across this tier, fleet hosts are referenced by their **region-3 + instance** shorthand: `ATL1...ATL5`, `DAL1...DAL5`, `DEN1...DEN5`, `NY1...NY5`, `CHI1...CHI4` (Chicago runs four instances since 2026-07). The mapping is `<region-code>{port - 27014}`. Region codes: `atlanta → ATL`, `dallas → DAL`, `denver → DEN`, `newyork → NY`, `chicago → CHI`. This shorthand was already in use in `match_id` (`{unix_ts}-ATL5`), is the canonical embed key for `ktp-crashreporter` (`ATL3 (<host>:<port>) — SIGSEGV in Mem_Free`), and is the operator vernacular ("ATL3 just died") — KTPAdminBot's `/ops` cog migrates to it incrementally so all admin-facing surfaces speak the same language.

#### KTPAntiCheat

League anti-cheat for competitive Day of Defeat (GoldSrc). **100% VAC-safe** — uses only standard OS-level APIs.

- **Role:** an external, evidence-based anti-cheat client. Players run it during competitive matches; it collects session evidence and uploads it for human review. It is **mandatory for league play and version-gated** — the backend tells clients the current required version, and the client self-updates.
- **Components:** signed desktop client (Avalonia UI) + ASP.NET Core API on the data server.
- **Repo:** private. The detection side stays unpublished on purpose — publishing what is checked and how would primarily serve people trying to evade it.
- **Integration with the game stack:** KTPMatchHandler 0.10.115+ announces match start/end to the AC backend so uploaded sessions correlate to specific KTP matches; every match-teardown path closes the match row (0.10.146).
- **Review workflow:** sessions that need attention surface as Discord embeds for the admin team. Decisions are made by humans, not automatically.

For methodology, contracts, schema, and operational detail, see the private repo's `docs/` directory.

---

#### KTPAdminBot

Discord-side admin + ops interface. Python / discord.py 2.x. Runs on the data server as systemd service `ktp-admin-bot.service`.

- **Repo:** private (operational tooling, holds bot tokens + internal admin command surface)
- **Role gate:** single-tier — only members holding the configured admin role on each guild can invoke any command
- **Command surface (top level):** `/ac` (anti-cheat admin), `/ops` (fleet operations), `/ktp` (league player commands), `/ticket` (league-website support tickets mirrored as Discord threads)
- **Multi-guild routing (0.8.0+):** single Discord application token can serve multiple guilds with per-guild command-set filtering — primary guild gets the full surface, optional secondary guilds get only the `/ops` subset

Implementation detail and command-by-command specifics live in the private repo.

---

#### KTPProfileAggregator

Standalone metrics aggregator daemon on the data server. Consumes engine-emitted profiler, spike and network-telemetry records from fleet logs and persists them to MySQL for the `/ops` commands, the daily performance rollup and the connection data in match reports.

- **Repo:** private
- **Cycle:** 5-minute paramiko-pull from each game-server log
- **Schema:** `ktp_telemetry_metrics` + `ktp_telemetry_watermarks` (the latter for clean restart re-sync without gaps), plus per-record-type tables for the network telemetry the engine has added since
- **Distinct from** the existing `ktp-server-monitor.py` cron — that polls RCON `stats` every minute for runtime stats; KTPProfileAggregator handles engine-emitted profiler/spike lines

---

#### KTPCrashReporter

Per-host inotify watcher + gdb wrapper that turns kernel-emitted core dumps into Discord embeds in `#ktp-crashes`. Runs as `ktp-crashreporter.service` on every game host (5 hosts × one service). The pre-condition (`kernel.core_pattern = /tmp/core.%e.%p.%t`) was set fleet-wide 2026-04-22 and persisted in `/etc/sysctl.d/99-ktp-coredump.conf`.

- **Path in this repo:** `monitoring/crashreporter/` — Python daemon (`report_core.py`), systemd unit, install script, Discord-embed schema, README
- **Trigger:** new `core.*` file appears in `/tmp` → inotify wakes the daemon; a periodic rescan catches anything inotify missed
- **Discord post:** embed with the friendly-alias header (e.g. `ATL3 (<host>:<port>) — SIGSEGV in Mem_Free`), top-20 backtrace, signal name, gdb command line. Posted via the Discord Relay's `/reply` endpoint with `X-Relay-Auth`; the secret is read at run time from the shared relay config, not from a private copy (a private copy was once left behind by a rotation, and crashes were captured with no alert posted). `@here` ping on first crash per server-alias per hour; subsequent crashes within the cooldown post silently
- **Sidecar files:** `*.bt` (full `gdb -batch` output: `bt`, `thread apply all bt`, `info registers`, `info proc mappings` — for deep dives) and `*.reported` (JSON state — alias, port, signal, top frame, post status; consumable by future MySQL trend ingestion). A `.reported` file is written on give-up as well as on success, so its `discord_posted` field, not its existence, says whether the alert was delivered. Both sidecars match a `core.*` glob: exclude them when counting cores. Re-processing a core regenerates its `.bt` against whatever engine binary is on disk at that moment, so copy a backtrace before re-arming anything after an engine swap
- **The core itself is preserved** — never deleted by the reporter. Run `gdb hlds_linux /tmp/core.hlds_linux.<pid>.<ts>` interactively for any deeper analysis

To run gdb on a saved core yourself (after the embed has surfaced):

```bash
ssh dodserver@<host>
gdb -q ~/dod-<port>/serverfiles/hlds_linux /tmp/core.hlds_linux.<pid>.<ts>
(gdb) bt
(gdb) thread apply all bt
(gdb) info registers
```

Install on a single host (idempotent — re-run anytime to update the daemon binary + service unit):

```bash
sudo ./monitoring/crashreporter/install.sh                # auto-detects region from primary IP
sudo ./monitoring/crashreporter/install.sh --region ATL   # override
```

---

## Complete Installation Guide

### Prerequisites

- **KTP-ReHLDS** - Custom engine binary
- **KTPAMXX** - Extension mode AMX Mod X
- **KTP-ReAPI** - Extension mode ReAPI module
- **KTP AMXX Curl** - HTTP module (for Discord integration)

**NOT Required:**
- ❌ Metamod
- ❌ Standard AMX Mod X
- ❌ Standard ReAPI

---

### Step 1: Install KTP-ReHLDS

```bash
# Backup existing engine
# Linux:
cp <hlds>/engine_i486.so <hlds>/engine_i486.so.backup
# Windows:
copy <hlds>\swds.dll <hlds>\swds.dll.backup

# Download KTP-ReHLDS from releases
# https://github.com/afraznein/KTP-ReHLDS/releases

# Install
# Linux:
cp engine_i486.so <hlds>/
# Windows:
copy swds.dll <hlds>\
```

---

### Step 2: Install KTPAMXX

```bash
# Download KTPAMXX from releases
# https://github.com/afraznein/KTPAMXX/releases

# Extract to game directory
# Creates: addons/ktpamx/

# Structure should be:
addons/ktpamx/
├── dlls/
│   └── ktpamx.dll (or ktpamx_i386.so)
├── configs/
│   ├── amxx.cfg
│   ├── plugins.ini
│   └── modules.ini
├── modules/
├── plugins/
└── scripting/
```

**Create the extension loader config** — this is the step that makes KTPAMXX load at all:

```bash
# File: <gamedir>/addons/extensions.ini   (for DoD: dod/addons/extensions.ini)
# Each line is resolved relative to the game directory, so the entry
# needs the addons/ prefix:
addons/ktpamx/dlls/ktpamx_i386.so
```

> ⚠️ **Get this path right.** The loader returns *silently* when no config is found, and the server boots as vanilla HLDS — no wall-penetration fix, no cvar enforcement, no match handler — with nothing but a single console line to show for it. After starting the server, verify with `rcon ktp_extension_loaded` (engine v3.22.0.928+): it must report `>= 1`.

---

### Step 3: Install Modules

```bash
# Install KTP-ReAPI
cp reapi_ktp_i386.so <game>/addons/ktpamx/modules/

# Install KTP AMXX Curl
cp amxxcurl_ktp_i386.so <game>/addons/ktpamx/modules/

# Install DODX (included with KTPAMXX)
cp dodx_ktp_i386.so <game>/addons/ktpamx/modules/

# Enable in modules.ini (the fleet's file uses the short names)
# addons/ktpamx/configs/modules.ini:
reapi
dodx
amxxcurl
; dodfun is not needed - its natives were ported to DODX
```

---

### Step 4: Install Plugins

```bash
# Enable in plugins.ini (order matters)
# addons/ktpamx/configs/plugins.ini:
admin.amxx              ; AMXX admin-flag base
stats_logging.amxx      ; DODX stats + capture streams, with match ID support
KTPAdminAudit.amxx      ; Admin audit
ktp_cvar.amxx           ; Cvar checker
ktp_file.amxx           ; File checker
KTPMatchHandler.amxx    ; Match handler (after the plugins above - uses DODX natives)
KTPHLTVRecorder.amxx    ; Optional: HLTV health checks + demo-rename markers
KTPPracticeMode.amxx    ; Optional
KTPGrenadeLoadout.amxx  ; Optional
KTPGrenadeDamage.amxx   ; Optional
```

---

### Step 5: Configure Server

#### server.cfg

```cfg
// ===== CRITICAL: Disable engine pause =====
pausable 0

// ===== KTPMatchHandler: Pause System =====
ktp_pause_duration "300"              // 5-minute base pause
ktp_pause_extension "120"             // 2-minute extensions
ktp_pause_max_extensions "0"          // 0 = extensions disabled (the default)
ktp_prepause_seconds "3"              // Countdown before pause (live match)
ktp_prematch_pause_seconds "3"        // Countdown before pause (pre-match)
ktp_pause_countdown "5"               // Unpause countdown duration
ktp_tech_budget_seconds "300"         // 5-min tech budget per team
ktp_unready_reminder_secs "30"        // Unready reminder interval
ktp_unpause_reminder_secs "15"        // Unpause reminder interval

// The ready quorum is not a cvar: it is fixed per match type in the plugin.
// Only .tech pauses are available to players; .pause and .tac are disabled.

// ===== KTPFileChecker =====
fc_separatelog "1"                    // 0 = engine log, 1 = AMX log (default), 2 = separate file
```

#### discord.ini

```ini
discord_relay_url=https://your-relay.run.app/reply
discord_auth_secret=your-secret-here
discord_channel_id=1234567890123456789

; Match-type specific channels (see config/online/discord.ini.example for the full key list)
discord_channel_id_12man=3333333333333333333
discord_channel_id_scrim=2222222222222222222
discord_channel_id_draft=4444444444444444444
discord_channel_id_audit=5555555555555555555
```

---

## Feature Comparison Matrix

| Feature              | Base AMX       | ReHLDS + ReAPI  | **KTP Stack**      |
|----------------------|----------------|-----------------|---------------------|
| **Engine**           | HLDS           | ReHLDS          | **KTP-ReHLDS**      |
| **Plugin Platform**  | AMX Mod X      | AMX Mod X       | **KTPAMXX**         |
| **API Module**       | None           | ReAPI + Metamod | **KTP-ReAPI**       |
| **Metamod Required** | Yes            | Yes             | **No**              |
| **Linux Support**    | Via Metamod    | Via Metamod     | **Native**          |
| Pause Method         | `server_cmd`   | ReAPI           | **ReAPI**           |
| HUD During Pause     | ❌ Frozen      | ❌ Frozen       | **✅ Real-time**    |
| Cvar Detection       | Polling     | Polling      | **Query rotation + engine callback, trie lookup** |
| Cvar Detection Speed | Plugin-dependent | Plugin-dependent | **Seconds for the priority tier** (tier size × tick, see KTPCvarChecker) |
| HTTP Module          | External       | cURL + Metamod  | **KTP Curl**        |
| File Checking        | Basic          | Basic           | **✅ Enhanced**     |
| Discord Integration  | Manual         | Manual          | **✅ Cloud Relay**  |
| Stats Separation     | ❌ None        | ❌ None         | **✅ Match-based**  |
| HLStatsX Integration | ❌ None        | ❌ None         | **✅ Full**         |

---

## Command Reference

> **Note:** KTPMatchHandler and KTPAdminAudit commands work with both `.` and `/` prefixes; the `.` prefix is preferred as it's shorter. KTPPracticeMode commands are registered with `.` only. A few read-only commands (`status`, `prestatus`) and `confirm`, `resume` and `tech` also answer as bare chat words; `cancel` does not (removed in KTPMatchHandler 0.10.178).

### Match Control

| Command            | Description                 | Notes                    |
|--------------------|-----------------------------|--------------------------|
| `.ktp <pw>`        | Initiate competitive match  | Requires season + password|
| `.ktpOT <pw>`      | Start explicit KTP overtime | Requires KTP password    |
| `.draftOT`         | Start explicit draft overtime| No password required    |
| `.draft`           | Start draft match           | Always available         |
| `.12man`           | Start 12-man match          | Always available         |
| `.scrim`           | Start scrim match           | Always available         |
| `.confirm`         | Confirm team ready          |                          |
| `.notconfirm`      | Withdraw team confirmation  |                          |
| `.ready`, `.rdy`   | Mark yourself ready         | Refused while your client blocks cvar corrections |
| `.notready`        | Mark yourself not ready     |                          |
| `.status`          | View match status           |                          |
| `.prestatus`       | View pre-start status       |                          |
| `.whoneedsready`   | List players not yet ready  |                          |
| `.cancel`          | Cancel pre-start or pending | Not while live; officials not after the 1st half |

### Pause Control

| Command           | Description               | Access        |
|-------------------|---------------------------|---------------|
| ~~`.pause`/`.tac`~~ | ~~Tactical pause~~     | **DISABLED**  |
| `.tech`, `.technical` | Technical pause (5s countdown) | Players on a team |
| `.resume`         | Request unpause           | Owner team    |
| `.go`             | Confirm unpause           | Other team    |
| `.ext`, `.extend` | Extend the pause          | Off while `ktp_pause_max_extensions` is 0 (default) |
| `.nodc`, `.stopdc`| Cancel disconnect pause   | Affected team |

### Team Names & Score

| Command              | Description               |
|----------------------|---------------------------|
| `.setallies <name>`  | Set Allies team name      |
| `.setaxis <name>`    | Set Axis team name        |
| `.names`             | View current team names   |
| `.resetnames`        | Reset to default names    |
| `.score`             | View current match score  |

### Help & Admin Commands

| Command                | Description                 |
|------------------------|-----------------------------|
| `.commands`, `.cmds`   | Show all commands (console) |
| `.cfg`                 | View current CVARs          |
| `.forcereset`, `ktp_forcereset` | Clear all match state (ADMIN_RCON, run twice within 10s to confirm) |
| `.restarthalf`, `.h2restart`, `ktp_restarthalf` | Restart the 2nd half at 0-0, keeping 1st-half scores (ADMIN_RCON, confirm) |
| `.setstate <half> <allies> <axis> <h1team1> <h1team2>` | Set match state directly; chat only, live non-OT match (ADMIN_RCON, confirm) |
| `.override_ready_limits` | Toggle the ready quorum for solo go-live validation (SteamID allowlist in source) |
| `ktp_pause`            | Server/RCON pause (ADMIN_RCON) |
| `.otbreak`, `.skip`    | Answer only that OT breaks are not supported |

### Admin Audit (KTPAdminAudit)

| Command           | Description              |
|-------------------|--------------------------|
| `.kick`           | Open kick menu           |
| `.ban`            | Open ban menu            |
| `.unban <steamid>`| Remove a timed ban       |
| `.changemap`      | Open map selection menu  |
| `.restart`        | Restart server           |
| `.quit`           | Shutdown server          |
| `ktp_kick`        | Console kick command     |
| `ktp_ban`         | Console ban command      |
| `ktp_unban`       | Console unban command    |
| `ktp_changemap`   | Console changemap command|

### Practice & HLTV

| Command                 | Description                                  |
|-------------------------|----------------------------------------------|
| `.practice` / `.prac`   | Enter practice mode (when no match active)   |
| `.endpractice` / `.endprac` | Exit practice mode                       |
| `.noclip` / `.nc`       | Toggle noclip (practice only)                |
| `.grenade` / `.nade`    | Spawn a team-appropriate grenade (practice)  |
| `.hltvrestart`          | Restart the paired HLTV instance (ADMIN_RCON)|

---

## GitHub Repositories

### KTP Core Stack

Version numbers are deliberately absent from these tables. What the fleet runs is recorded in the fleet version table and identified by checksum; each repository's `CHANGELOG.md` has the release history.

| Layer    | Repository                                              | Description                         |
|----------|---------------------------------------------------------|-------------------------------------|
| Engine   | [KTP-ReHLDS](https://github.com/afraznein/KTP-ReHLDS)    | Custom ReHLDS with extension loader, frame profiler, async log writer and lag-compensation telemetry |
| SDK      | [KTP HLSDK](https://github.com/afraznein/KTPhlsdk)      | SDK headers with callback support   |
| Platform | [KTPAMXX](https://github.com/afraznein/KTPAMXX)         | AMX Mod X extension-mode fork with JIT, async CLog and lifecycle fixes. Ships two artifacts, the core and the DODX module, versioned independently |
| Bridge   | [KTP-ReAPI](https://github.com/afraznein/KTP-ReAPI)     | ReAPI extension-mode fork |
| HTTP     | [KTP AMXX Curl](https://github.com/afraznein/KTPAMXXCurl)| Non-blocking HTTP module |

### Application Plugins

| Plugin        | Repository                                                      | Description                    |
|---------------|-----------------------------------------------------------------|--------------------------------|
| Match Handler | [KTPMatchHandler](https://github.com/afraznein/KTPMatchHandler) | Match workflow, explicit OT, score persistence, HLStatsX and anti-cheat integration |
| HLTV Recorder | [KTPHLTVRecorder](https://github.com/afraznein/KTPHLTVRecorder) | HLTV health checks and demo-rename markers (recording is always on) |
| Cvar Checker  | [KTPCvarChecker](https://github.com/afraznein/KTPCvarChecker)   | Real-time cvar enforcement |
| File Checker  | KTPFileChecker (private)                                        | File consistency checks with Discord reporting (audit-only) |
| Admin Audit   | [KTPAdminAudit](https://github.com/afraznein/KTPAdminAudit)     | Menu-based kick/ban/changemap, timed bans, central ban list, audit |
| Practice Mode | [KTPPracticeMode](https://github.com/afraznein/KTPPracticeMode) | Practice mode with noclip and grenades |
| Grenades      | [KTPGrenades](https://github.com/afraznein/KTPGrenades)         | Grenade loadout and damage reduction (two plugins) |
| Score Tracker | [KTPScoreTracker](https://github.com/afraznein/KTPScoreTracker) | Verbose capture scoring for HLStatsX |
| HUD Observer  | [DoD-hud-observer](https://github.com/JimmyLockhart65616/DoD-hud-observer) | Spectator and broadcast HUD by Jimmy Lockhart, maintained and versioned in his repo |

All KTP plugins adopt the `ktp_version_reporter` shared include. `rcon amx_ktp_versions` reports name + version + git SHA + UTC build time across all loaded KTP plugins.

### Supporting Infrastructure

| Service          | Repository                                                        | Description                |
|------------------|-------------------------------------------------------------------|----------------------------|
| Discord Relay    | [Discord Relay](https://github.com/afraznein/KTPDiscordRelay)       | Cloud Run Discord API proxy |
| HLStatsX         | [KTPHLStatsX](https://github.com/afraznein/KTPHLStatsX)           | Stats daemon: per-half match stats, batched processing, match telemetry tables |
| File Distributor | [KTPFileDistributor](https://github.com/afraznein/KTPFileDistributor) | Watches a directory and pushes changes to every instance over SFTP |
| Infrastructure   | [KTPInfrastructure](https://github.com/afraznein/KTPInfrastructure) | This repo: provisioning, wave tooling, monitoring, match-report pipeline, test tiers |
| ~~HLTV Kicker~~  | [KTPHLTVKicker](https://github.com/afraznein/KTPHLTVKicker)       | DEFUNCT - replaced by systemd restarts |
| KTPAntiCheat     | (private)                                                         | League anti-cheat client + API — see "Admin Infrastructure" section |
| KTPAdminBot      | (private)                                                         | Discord admin/ops bot — see "Admin Infrastructure" section |
| KTPProfileAggregator | (private)                                                     | Metrics aggregator daemon — see "Admin Infrastructure" section |
| League website   | (private)                                                         | ktpleague.gg: seasons, rosters, match pages and the admin area |

### Upstream Projects

| Project   | Repository                                         | Description                 |
|-----------|----------------------------------------------------|-----------------------------|
| ReHLDS    | [rehlds](https://github.com/dreamstalker/rehlds)   | Original ReHLDS             |
| ReAPI     | [reapi](https://github.com/s1lentq/reapi)          | Original ReAPI module       |
| AMX Mod X | [amxmodx](https://github.com/alliedmodders/amxmodx)| Original scripting platform |
| AmxxCurl  | [AmxxCurl](https://github.com/Polarhigh/AmxxCurl)  | Original cURL module        |
| HLStatsX  | [hlstatsx](https://github.com/A1mDev/hlstatsx-community-edition) | Original HLStatsX |

---

## Author

**Nein_**
- GitHub: [@afraznein](https://github.com/afraznein)
- Project: KTP Competitive Infrastructure

---

## Acknowledgments

**KTP Stack Development:**
- **Nein_** ([@afraznein](https://github.com/afraznein)) - Architecture design, all KTP forks and modifications
- **JimmyLockhart65616** ([@JimmyLockhart65616](https://github.com/JimmyLockhart65616)) - Ongoing collaborator across the KTP stack — code review, bug fixes, infrastructure tooling

**Upstream Projects:**
- **dreamstalker** - Original ReHLDS project
- **s1lentq** - Original ReAPI and ReGameDLL
- **AlliedModders** - AMX Mod X platform
- **Polarhigh** - Original AmxxCurl module
- **SubStream** - Original FCOS cvar checker
- **ConnorMcLeod** - Original file checker code
- **Valve** - GoldSrc engine and Half-Life SDK

**Community:**
- **KTP Community** - Testing, feedback, and competitive insights
- **Day of Defeat Community** - Continued support for competitive play

---

<div align="center">

**Professional-grade match management for Day of Defeat**

*No Metamod Required • Real-time Pause Controls • Instant Anti-Cheat • Discord Integration • Match-Based Stats*

*Cross-platform: Windows + Linux*

**Last Updated:** 2026-11-28

</div>
