# KTP Development History

> Development timeline for the KTP competitive Day of Defeat server infrastructure — covers the full stack (engine, scripting platform, modules, match-handling plugins, anti-cheat, admin bot, infrastructure).
>
> **Doc home note:** This file (and `technical_guide.md`) used to live in `KTPMatchHandler/` for historical reasons — they predated the existence of `KTPInfrastructure/`. Moved to their proper home 2026-04-25.

| Metric | Value |
|--------|-------|
| **Project Duration** | October 2025 - Present |
| **Total Repositories** | 20+ |
| **Estimated Development Hours** | 2300-2910 through mid-August 2026 (not estimated after that) |
| **Last Updated** | 2026-11-28 |

**Doc convention going forward:** Major releases (architectural changes, root-causes, incident responses) get full prose. Minor/patch releases get one-line entries in component-version tables. Reduces maintenance burden vs. backfilling per-version detail that's already in repo CHANGELOG files.

---

## Table of Contents

- [Monthly Scope Summary](#monthly-scope-summary)
- [Architecture Decision Records](#architecture-decision-records)
  - [ADR-001: Eliminate Metamod (Extension Mode)](#adr-001-eliminate-metamod-extension-mode)
- [October 2025](#october-2025---foundation) - Foundation
- [November 2025](#november-2025---platform-development) - Platform Development
- [December 2025](#december-2025---feature-complete) - Feature Complete
- [January 2026](#january-2026---stability--polish) - Stability & Polish
- [February 2026](#february-2026---bare-metal--performance) - Bare Metal & Performance
- [March 2026](#march-2026---jit--code-review) - JIT & Code Review
- [April 2026](#april-2026---engine-threading-jit-activation-stack-expansion) - Engine Threading, JIT, Stack Expansion
- [May 2026](#may-2026---hltv-rebuild-1000fps-shutdown-races) - HLTV Rebuild, 1000fps, Shutdown Races
- [June 2026](#june-2026---hitreg-audit--lan-preparation) - Hitreg Audit & LAN Preparation
- [July 2026](#july-2026---root-cause-month) - Root-Cause Month
- [August 2026](#august-2026---checks-that-lie) - Checks That Lie
- [Late August 2026](#late-august-2026---the-capture-contract-and-the-abi-wave) - The Capture Contract and the ABI Wave
- [September 2026](#september-2026---season-10-on-instruments) - Season 10 on Instruments
- [October 2026](#october-2026---per-shot-evidence) - Per-Shot Evidence
- [November 2026](#november-2026---doors-playoffs-and-provenance) - Doors, Playoffs and Provenance

---

## Monthly Scope Summary

| Month | Est. Hours | Focus Areas |
|-------|-----------|-------------|
| October 2025 | 120-150 | Foundation - initial plugins, Discord bots, relay service |
| November 2025 | 180-225 | Platform (C++ ReAPI/KTPAMXX), major plugin rewrites |
| December 2025 | 300-375 | Feature-complete push - overtime, extension mode, v1.0 releases |
| January 2026 | 120-150 | Stability, polish, explicit OT, admin tools |
| February 2026 | 240-320 | Bare metal migration, performance optimization, lag investigation, CPU isolation, bug audit, 2 new server deployments |
| March 2026 | 220-280 | JIT re-enablement, 3-round KTPAMXX code review (60+ fixes), fleet-wide plugin audit, match system performance, score persistence fix, engine profiler optimization |
| April 2026 | 220-280 | Engine threading (917-920), full-stack optimization pass, JIT activation, KTPAntiCheat launch, KTPAdminBot launch, KTPProfileAggregator launch, fleet outage recovery, AntiCheat integration phases 1-5 + 8.x, ktp_version_reporter rollout across all 9 plugins |
| May 2026 | 200-260 | HLTV always-on recording rebuild (1.7.0 + renamer service), 1000fps at idle CPU (absgrid + sys_ticrate), AmxxCurl shutdown-race saga begins, HPAK closure, score-persistence build, Tier-2 test runner live, credential rotation |
| June 2026 | 200-260 | Fleet hitreg audit (lag-compensation root cause, `sv_unlagsamples 1`), engine spike-attribution telemetry (.925/.926), LAN provisioning dry-run, Tier-2 made self-sustaining, WSDoD LAN web app |
| July 2026 | 260-340 | Root-cause month: async log writers (engine + AMXX), extension-mode shutdown callback, score persistence live, full-stack review fix waves, socket-lifecycle fix, monitoring rework (Netdata retired), pre-LAN release train |
| August 2026 (through 08-15) | 200-260 | Engine auto-ban repair (.930) + spike-attribution cut (.931), KTPAMXX extension-parity batch + split-artifact discipline (2.7.25-2.7.28), MatchHandler OT correctness cluster + match-telemetry uploads (0.10.147-161), August plugin wave, central ban distribution, HLStatsX ingest fixes, preprod/Lane B CI buildout, credential-rotation completion |
| **Total through mid-August** | **2300-2910** | |
| Late August 2026 | not estimated | Capture manifest and health contract between the stats plugin and the daemon, the coordinated API-version wave, control-point identity from the game DLL, build scripts that fail on failure, the league site starting to receive fleet data |
| September 2026 | not estimated | Season 10 launch, engine network and lag-compensation telemetry, per-shot capture and gap repair, match reports and the rating ladder, wave ledger, deploy manifest, script freshness guard, FastDL over HTTPS |
| October 2026 | not estimated | Per-shot rewind records and the lag-compensation ceiling decision, per-client network slices, extension-mode dispatch fixes, shared staging and the match-day rule, connection data in match reports, the connection-test node |
| November 2026 (through 11-28) | not estimated | Door physics at high frame rate (fixed-rate stepping, reversal guard), build provenance refusals, anti-cheat readiness report at go-live, CI runners split by privilege, playoffs and the site's admin audit trail |

### Repository Breakdown

| Category | Count | Projects |
|----------|-------|----------|
| Core Engine (C++) | 4 | KTPReHLDS, KTPAMXX, KTPReAPI, KTPAmxxCurl |
| Game Plugins (Pawn) | 9 | KTPMatchHandler, KTPCvarChecker, KTPFileChecker, KTPAdminAudit, KTPHLTVRecorder, KTPPracticeMode, KTPGrenadeLoadout, KTPGrenadeDamage, KTPScoreTracker |
| Anti-Cheat (C# .NET / Avalonia + ASP.NET Core API) | 1 | KTPAntiCheat (added April 2026) |
| Discord Admin Bot (Python / discord.py) | 1 | KTPAdminBot (added April 2026) |
| Backend Services | 4 | Discord Relay, KTPFileDistributor, KTPHLStatsX, KTPProfileAggregator (added April 2026) |
| Discord Bots | 2 | KTPScoreBot-ScoreParser, KTPScoreBot-WeeklyMatches |
| League Website | 1 | ktpleague.gg (private repo; receives fleet status, match reports and anti-cheat review from this stack since August 2026) |
| Supporting repos | 4 | KTPDoDServerConfig (server config, private), KTPDemoAnalyzer (private), KTP_Documentation (ruleset), KTPhlsdk |

---

## Architecture Decision Records

Foundational architectural decisions with the analysis that drove them. These are not month-keyed because they shaped everything that followed; they live in their own section so a future reader (or future me) can find "why is the stack shaped this way" without paging through monthly progress logs.

### ADR-001: Eliminate Metamod (Extension Mode)

**Decision:** KTPAMXX loads as a ReHLDS extension via `<gamedir>/addons/extensions.ini` (`dod/addons/extensions.ini`) instead of as a Metamod plugin. Metamod is not present in any KTP deployment.

**Date:** Foundational (Oct/Nov 2025 — predates the rest of the stack).

**Why:** Wall penetration (bullets passing through surfaces) **breaks** when running ReHLDS + Metamod together — any version of Metamod. This is game-breaking for competitive Day of Defeat where wall bangs are a core mechanic.

| Configuration | Wall Penetration |
|--------------|------------------|
| ReHLDS + DoD (no Metamod) | **WORKS** |
| Vanilla HLDS + Metamod + DoD | **WORKS** |
| ReHLDS + Metamod + DoD | **BROKEN** |

**Symptoms:** Bullets stop at the first surface. No exit holes, no penetration effects.

#### Debug analysis

Debug logging added to ReHLDS's `PF_traceline_DLL` revealed identical trace inputs but divergent behavior:

**With Metamod (broken):**
```
Trace #1: frac=0.0496 ss=0 as=0  (bullet hits wall)
Trace #2: frac=0.0000 ss=1 as=0  (inside wall)
Trace #3: frac=0.0600 ss=0 as=0  (exit point found)
-- DoD stops here --
```

**Without Metamod (working):**
```
Trace #1: frac=0.0496 ss=0 as=0  (bullet hits wall)
Trace #2: frac=0.0000 ss=1 as=0  (inside wall)
Trace #3: frac=0.0600 ss=0 as=0  (exit point found)
Trace #4: frac=0.XXXX ss=0 as=0  (penetration continues)
Trace #5: frac=0.XXXX ss=0 as=0  (damage calculation)
```

Trace #1-3 are byte-identical between the two configs — same fractions, same positions, same flags. But DoD makes a different internal decision after trace #3: with Metamod present it stops; without Metamod it continues to traces #4-5 (actual penetration math).

#### What was ruled out

Systematic API-bypass testing:

| Test | Result |
|------|--------|
| Bypass individual trace wrappers | Still broken |
| Bypass ALL trace wrappers | Still broken |
| Pass original `enginefuncs_t` directly to DoD | Still broken |
| Pass original `DLL_FUNCTIONS` to engine | Still broken |
| Pass original `NEW_DLL_FUNCTIONS` to engine | Still broken |
| All three tables bypassed simultaneously | **Still broken** |

Even with complete API bypass — DoD receiving original ReHLDS functions, engine receiving original DoD functions, no Metamod wrappers in the call chain — wall penetration still fails.

#### Root cause

**The mere presence of Metamod in the DLL loading chain changes DoD's internal state.**

The issue is not in the API tables. It's in the loading process itself:

1. ReHLDS calls `GiveFnptrsToDll` to Metamod (which is presenting itself as the game DLL)
2. Metamod calls `GiveFnptrsToDll` to the real DoD
3. DoD receives the enginefuncs table from Metamod's address space

DoD appears to be making decisions based on something other than the function pointers themselves — possibly the address of the table, module addresses, initialization timing, or memory layout assumptions.

Vanilla HLDS + Metamod works because they were developed together and whatever assumptions DoD makes are satisfied. ReHLDS, as a reimplementation, has subtle differences that break that contract.

#### The decision

Bypass Metamod entirely via a KTP-ReHLDS extension loader:

```
Previous (BROKEN):           Decided (WORKING):
ReHLDS → Metamod → AMXX      ReHLDS → DoD
       → DoD                    ↓
                              KTPAMXX (loaded via extensions.ini)
```

This discovery is the load-bearing reason the entire KTP architecture is shaped the way it is. Eliminating Metamod isn't a preference — it's a technical requirement for competitive Day of Defeat on ReHLDS.

#### Downstream consequences

Every part of the stack inherited from this decision:
- **KTPAMXX** had to be forked from AMX Mod X to load as a ReHLDS extension instead of a Metamod plugin (changes AMXX_Attach signature, GetEngineFuncs sourcing, module-load lifecycle).
- **KTP-ReAPI** had to be forked from ReAPI to use KTPAMXX's `MF_GetEngineFuncs()` instead of Metamod's hook tables.
- **DODX module** had to learn to use ReHLDS hookchains (`SV_PlayerRunPreThink` etc.) instead of Metamod's PreThink hook.
- **Linux deployment** became viable for the first time — the traditional AMXX-on-Linux story required Metamod, which broke wall penetration. KTP's extension mode means Linux servers run with full feature parity.

The TECHNICAL_GUIDE describes the resulting architecture (six-layer stack, hookchain interfaces, extension loading sequence). This ADR is the why-it's-that-shape record.

---

## October 2025 - Foundation

**Initial Project Setup & Foundation**

This month established the core infrastructure for the KTP competitive server stack. Work included designing the overall architecture, setting up development environments for both Windows and Linux (WSL), and creating the foundational plugins that would later be expanded.

- **KTPMatchHandler**: Built the initial match workflow system from scratch, including the two-phase pre-start confirmation flow (captain initiates → opponent confirms), the ready system requiring minimum players per team, tactical and technical pause infrastructure with per-team budgets, map configuration loading from custom INI format, and initial Discord webhook integration for match notifications. Extensive research into DoD game mechanics and AMX Mod X plugin development.

- **KTPCvarChecker**: Adapted my existing CVAR checker for AMX 1.10. Developed versions 1.0 through 5.0 of the client variable enforcement system. Created the cvar monitoring architecture, violation detection and kick logic, player notification systems, and the configuration file format for defining monitored cvars with allowed value ranges.

- **KTPScoreBot-ScoreParser** (Discord Bot): Built a Node.js Discord bot that uses text extraction, score pattern matching, and formatted response generation to parse match scores in Discord channels.

- **KTPScoreBot-WeeklyMatches** (Discord Bot): Created a Discord bot for weekly match announcements with significant iteration - went through 4 major rewrites (v1-v4) to handle Discord embed limits, table formatting challenges, and timezone issues. Parses match schedules from web sources and generates formatted announcements.

- **Discord Relay**: Deployed a Google Cloud Run service acting as a webhook proxy between game servers and Discord API. Handles authentication, rate limiting, and provides a stable endpoint for the curl-based game server integrations. Required learning GCP deployment, Cloud Run configuration, and Discord API integration.

- **KTPFileChecker**: Adapted my existing File checker for AMX 1.10. Developed new version of client-side file consistency validation to detect modified game files (sprites, models, sounds) that could provide unfair advantages.

---

## November 2025 - Platform Development

**Focus: C++ Engine Work**

This month involved significant C++ development work on the core engine components. The focus was building custom forks of ReAPI and AMX Mod X to support features not available in upstream versions, particularly around the pause system and real-time cvar detection.

- **KTPMatchHandler v0.4.0-0.5.0**: Major pause system overhaul representing a complete rewrite of pause handling. Integrated with ReAPI for native `rh_set_server_pause()` control that works even with `pausable 0`. Implemented real-time HUD countdown updates during pause via the `RH_SV_UpdatePausedHUD` hook (required custom ReHLDS/ReAPI development). Added disconnect auto-pause with cancellable 10-second countdown. Created the match type system supporting COMPETITIVE, SCRIM, and 12MAN modes with per-type configurations and Discord channel routing. Implemented half tracking for automatic 1st/2nd half detection. Built player roster logging with SteamID and IP capture for competitive accountability.

- **KTPAMXX** (Custom AMX Mod X Fork): Forked AMX Mod X and added the `client_cvar_changed` forward that fires in real-time when clients respond to cvar queries - this required understanding the AMXX plugin callback system and the HL engine's cvar query mechanism. Set up cross-platform build system for both Windows (Visual Studio) and Linux (GCC via WSL). Created initial documentation and established the fork's divergence from upstream.

- **KTPReAPI** (ReAPI Fork): Forked ReAPI and integrated KTP-ReHLDS custom headers. Added the `RH_SV_UpdatePausedHUD` hook that fires every frame during server pause - this required reverse engineering the ReHLDS pause implementation and adding a new hook point. Ensured Windows XP compatibility for legacy server deployments. This C++ work required deep understanding of the ReHLDS/ReAPI architecture and GoldSrc engine internals.

- **KTPCvarChecker v5.4-7.5**: Achieved 60% reduction in function calls through major performance optimization pass. Implemented priority-based periodic monitoring that checks high-risk cvars more frequently. Updated for ReHLDS compatibility and the new real-time cvar detection via KTPAMXX's `client_cvar_changed` forward.

- **KTPScoreBot-WeeklyMatches v3.0-4.1**: Complete rewrite of the weekly match bot. Added playoff bracket parser for tournament phases. Fixed timezone offset issues causing wrong match dates/times. Improved week detection logic for current week window handling.

- **KTPAdminAudit**: Initial versions of the admin action logging plugin. Menu-based interface for kick/ban operations with audit trail logging to Discord.

---

## December 2025 - Feature Complete

**Focus: Feature-Complete Release Push (Largest Development Month)**

December represented the most intensive development period, pushing all major components to feature-complete status. The crown achievement was the complete overtime system in KTPMatchHandler along with the "extension mode" architecture that allows KTPAMXX to run without Metamod.

- **KTPMatchHandler v0.5.1-0.10.1**: This version range represents approximately 50 micro-releases with extensive feature development. v0.5.1-0.5.2 fixed critical bugs including a cURL header memory leak and tech pause budget integer underflow. v0.6.0 added unique match ID system (`KTP-{timestamp}-{map}`) and the `/whoneedsready` command. v0.7.0-0.7.1 integrated with HLStatsX for clean warmup vs match stats separation, added match context persistence via localinfo keys that survive map changes. v0.8.0 added match score tracking via TeamScore message hooks, Discord match-end notifications with winner announcement, and custom team name support. v0.9.0 introduced KTP season control with password protection and the DRAFT match type. v0.9.1-0.9.16 refined Discord embed formatting, periodic score saving, and score restoration after round restarts. **v0.10.1 delivered the complete Overtime System**: automatic OT trigger on tied regulation, 60-second break voting period, 5-minute OT rounds with team side swaps, tech budget reset at OT start, infinite rounds until winner, and full state persistence across map changes via localinfo.

- **KTPAMXX v2.0-2.6.1**: Massive development on the custom AMX Mod X fork. v2.0 established the KTP AMX foundation. v2.1.0 added map change support and client commands in extension mode. v2.2.0 enabled event and logevent support in extension mode. v2.4.0 was a complete rewrite of the DODX module for extension mode compatibility. v2.5.0 added HLStatsX integration natives (`dodx_flush_all_stats`, `dodx_reset_all_stats`, `dodx_set_match_id`) and fixed `get_user_msgid`. v2.6.0 added `ktp_drop_client` native and gamerules access. v2.6.1 introduced `ktp_discord.inc` shared include and the `RH_SV_Rcon` hook for RCON audit logging. The extension mode architecture allows KTPAMXX to load as a ReHLDS extension directly, bypassing Metamod entirely - this was critical because Metamod breaks wall penetration in DoD.

- **KTPReAPI v5.25-5.29**: v5.25.0 achieved "Extension Mode" - the ability to run without Metamod by loading as a ReHLDS extension. Added 10 ReHLDS extension mode hooks required for AMXX/DODX compatibility. v5.29 added the `RH_SV_Rcon` hook that fires on every RCON command for audit logging purposes.

- **KTPAmxxCurl**: Forked the upstream AMXX curl module and removed all Metamod dependencies. Integrated with KTPAMXX's `MF_RegModuleFrameFunc()` frame callback API for non-blocking HTTP operations. This enables Discord webhook calls from plugins without blocking the game server.

- **KTPHLTVRecorder v1.0.0**: Initial release of automatic HLTV recording triggered by KTPMatchHandler forwards. Sends UDP RCON commands to paired HLTV server instances. Demo files named by match type and ID for easy organization.

- **KTPCvarChecker v7.5-7.7**: Added `cl_filterstuffcmd` detection - this client cvar can be abused to ignore server cvar queries. Integrated shared Discord notification via `ktp_discord.inc`.

- **KTPAdminAudit v1.2-2.2**: v1.2.0 established initial admin audit logging. v2.1.0 added menu-based kick/ban interface with ReHLDS integration for reliable client dropping. v2.2.0 added RCON audit logging via the new `RH_SV_Rcon` hook.

- **KTPFileDistributor v1.0.0**: Initial release of the file distribution server. Node.js service that serves game files to servers clients and notifies Discord when files are downloaded. Helps track which servers have successfully received the uploads. Used for rapid deployment of updates (maps, configs, plugin updates, etc.)

- **KTPHLStatsX**: Set up HLStatsX:CE (Community Edition) with KTP-specific modifications. Added match ID tracking support so stats can be correlated to specific matches. Integrated with KTPMatchHandler's `KTP_MATCH_START` and `KTP_MATCH_END` log markers.

- **Discord Relay v1.0.1**: Bug fix for `fetchWithRetries()` argument format.

---

## January 2026 - Stability & Polish

**Focus: Production Hardening & Administrative Tools**

January focused on production stability, fixing edge cases discovered during real matches, and adding administrative tools. The explicit overtime command system was a significant rework based on player feedback.

### KTPMatchHandler v0.10.30-0.10.65

| Version Range | Key Changes |
|---------------|-------------|
| v0.10.27-28 | Changelevel hooks (`RH_PF_changelevel_I`) for reliable match state finalization |
| v0.10.30 | `.commands` help listing, HLTV reminders, 2nd half pending HUD |
| v0.10.32-34 | Critical OT recursive loop crash fix |
| v0.10.35 | Tactical pauses disabled (tech-only policy) |
| v0.10.36 | Discord channel routing for 12man/draft matches |
| v0.10.37 | Server hostname in match IDs |
| **v0.10.38** | **1.3 Community Discord 12man integration** with Queue ID |
| v0.10.41 | Map config prefix matching fix (longer keys first) |
| **v0.10.43** | **Explicit `.ktpOT` and `.draftOT` commands** (replaces automatic OT) |
| v0.10.44 | Intermission auto-DC fix |
| v0.10.45 | Dynamic server hostname reflecting match state |
| v0.10.46 | Match-type-specific ready requirements (6v6 KTP, 5v5 others) |
| **v0.10.47** | **`.forcereset` admin command** for recovering abandoned servers |
| v0.10.48 | ~190 lines dead code cleanup, compiler warnings fixed |
| v0.10.49 | Standard AMXX logging for daily rotation |
| v0.10.50-52 | Roster and ready counter bugs after halftime |
| **v0.10.53** | **Auto-DC tuning** (30s delay, competitive-only) |
| v0.10.54 | Experimental pause overlay disable (`showpause 0`) |
| **v0.10.55** | **`.cancel` during 2nd half pending**, Discord embed uniformity |
| **v0.10.59** | **Simplified match IDs** (`{timestamp}-{shortHostname}`), hostname timing fix |
| v0.10.60 | Expanded `.commands` output with admin/other plugin commands |
| **v0.10.61** | **Ready team label fix** - shows "Allies"/"Axis" not team identity in 2nd half |
| **v0.10.62** | **Draft match duration** - 15-minute halves (was 20 minutes) |
| v0.10.63 | `.grenade` in `.commands` help, hostname caching fix (1s delay) |
| v0.10.64 | Pause chat relay via `client_print` bypass |
| **v0.10.65** | **Silent pause mode** - `ktp_silent_pause` cvar hides client overlay |

### Other Component Updates

| Component | Version | Key Changes |
|-----------|---------|-------------|
| **KTP-ReHLDS** | v3.22.0.904 | Silent pause mode (`ktp_silent_pause`), hostname broadcast hooks |
| **KTPAMXX** | v2.6.7 | `dod_damage_pre` forward, grenade natives, player manipulation natives, noclip |
| **KTPReAPI** | v5.29.0.362-ktp | Map change interception hooks (`RH_PF_changelevel_I`, `RH_Host_Changelevel_f`) |
| **KTPCvarChecker** | v7.12 | Debug cleanup, Discord toggle cvar, KTP emoji branding, notification grouping |
| **KTPFileChecker** | v2.3 | Discord notification grouping, fc_checkmodels cvar |
| **KTPAdminAudit** | v2.7.3 | Map change auditing, RCON quit/exit blocking, changemap countdown fix |
| **KTPAmxxCurl** | v1.2.0-ktp | Use-after-free fix, handle allocation fix, socket map cleanup |
| **KTPFileDistributor** | v1.1.0 | Multi-channel Discord support |
| **KTPHLStatsX** | v0.2.2 | Player tracking, stats aggregation, half detection regex, debug logging |

### New Plugins (January 2026)

| Component | Version | Description |
|-----------|---------|-------------|
| **KTPPracticeMode** | v1.3.0 | Practice mode with infinite grenades, HUD indicator, `.grenade` command |
| **KTPGrenadeLoadout** | v1.0.3 | Custom grenade loadouts per class via INI config |
| **KTPGrenadeDamage** | v1.0.2 | Grenade damage reduction by configurable percentage |

### KTPHLTVRecorder v1.0.4-1.3.0

| Version | Changes |
|---------|---------|
| v1.0.4 | Config parsing fix, improved logging |
| **v1.1.0-1.1.1** | **Major rewrite: HTTP API** replaces UDP RCON via FIFO pipes |
| v1.2.0 | Match type support for all KTPMatchHandler types |
| **v1.2.1** | **`.hltvrestart` admin command** with Discord audit notification |
| **v1.2.2** | Orphaned recording cleanup on plugin startup/shutdown |
| **v1.3.0** | **Per-half demo files** - each half gets `_h1`, `_h2`, `_ot1` suffix |

- **KTPCvarChecker v7.8-7.9**: v7.8 cleaned up debug logging. v7.9 added Discord toggle cvar for enabling/disabling notifications.

- **KTPAdminAudit v2.6.0**: Added map change command auditing, server control command tracking, and console command audit logging.

- **KTPAmxxCurl**: Fixed critical segfaults in async curl handling - use-after-free bugs where raw pointers were passed to ASIO async callbacks and could be deleted before callback execution. Changed to `shared_ptr` tracking. Fixed handle allocation collision bug and stale socket map entries.

- **KTPFileDistributor v1.1.0**: Added multi-channel Discord support via `AdditionalChannelIds` configuration.

- **Server Infrastructure**: Deployed Atlanta 2-5 server cluster (ports 27016-27019) with full LinuxGSM configuration, HLStatsX integration, and KTPFileDistributor setup. Configured HLTV instances 27021-27024 with systemd services and scheduled restart timers. Diagnosed and fixed UDP buffer exhaustion issue (47k+ RcvbufErrors) by increasing kernel buffer sizes from 208KB to 25MB. Documented server setup procedures for future deployments. **Deployed Dallas game server cluster** (on the deprecated VPS era, whose addresses have since been re-leased by the provider; Dallas has since moved to baremetal) with identical configuration. **Added nightly scheduled restarts** at 3 AM ET for both Atlanta and Dallas game servers with Discord embed notifications (live-updating: shows "In Progress" then edits to "Complete"). Fixed LinuxGSM "old type tmux session" bug that caused spurious server restarts by patching `command_monitor.sh` on all instances.

---

## February 2026 - Bare Metal & Performance

**Focus: Infrastructure Migration & Performance Optimization**

February marked the transition from VPS hosting to dedicated bare metal servers, eliminating CPU steal issues that plagued competitive matches. Significant performance optimization research led to new engine-level profiling capabilities.

### Bare Metal Deployment

| Server | IP | Hardware | Status |
|--------|-----|----------|--------|
| Denver | `<DEN_GAME_IP>` | Xeon E3-1240 V2, 16GB | Deployed 01/30 |
| Atlanta | `<ATL_BM_GAME_IP>` | Xeon E3-1271v3, 32GB | Deployed 02/01 |
| Dallas | `<DAL_GAME_IP>` | Xeon E3-1271v3, 32GB | Deployed 02/03 |

**Why Bare Metal:** GoldSrc's 1000 tick rate is especially vulnerable to CPU steal. A 20ms steal at 1000 tick means 20 missed ticks, while the same steal at 64 tick (CS2) only misses ~1 tick.

### KTP-ReHLDS v3.22.0.904

**Frame Profiling System:**
- `ktp_profile_frame` cvar - Enable/disable frame time profiling
- `ktp_profile_interval` cvar - Seconds between summary logs (default: 10)
- Tracks: SV_ReadPackets, SV_Physics, SV_SendClientMessages, peak edict count
- Low overhead: accumulates per-frame, logs summary every N seconds

**Host_FilterTime FPS Fix:**
- Original: `1.0f / (fps + 1.0f)` capped servers at sys_ticrate - 1
- Fixed: `1.0 / fps` allows true 1000 fps at sys_ticrate 1000
- Changed `fps` variable from float to double for precision

### KTPAMXX v2.6.8-2.6.9

**v2.6.9:**
- Runtime pdata offset detection - auto-detects Linux offsets for grenade manipulation
- Ubuntu 22.04: +5 offset adjustment, Ubuntu 24.04: +4 offset adjustment
- Eliminates need for separate binaries per OS version
- Admin flag accumulation bug fix - admin flags now accumulate correctly across multiple entries

**v2.6.8 - Extension Mode Header Stubs:**
- Complete Metamod-free compilation support for third-party modules
- Enables modules like amxxcurl to compile without Metamod SDK headers

### KTPMatchHandler v0.10.66-0.10.69

**v0.10.69:**
- `ktp_match_competitive` cvar for programmatic match state detection
- `KTP_HALF_END` log event for accurate first-half end time in HLStatsX
- Team name reset on match end (prevents stale names carrying over)

**v0.10.68:**
- Team name reset fix for match cleanup

**v0.10.67:**
- HLStatsX stats timing - Reduced KTP_MATCH_START delay from 100ms to 10ms
- Abandoned match stats fix - Added `dodx_flush_all_stats()` before KTP_MATCH_END
- Enhanced changelevel debug logging for map transition diagnostics

**v0.10.66:**
- HLStatsX first half stats fix - KTP_MATCH_START log now uses delayed task

### KTPHLTVRecorder v1.4.0

- Pre-match HLTV health check before starting recording
- Automatic recovery attempt if health check fails
- Discord + in-game chat alerts when recording may not work
- Callback failure detection for recording command errors

### KTPAmxxCurl v1.2.1-ktp

- Forward registration validation prevents silent callback failures
- Detailed callback logging with forward ID
- WriteCallback diagnostics and graceful fallback

### KTPInfrastructure v1.1.0-1.2.0

**v1.2.0:**
- Comprehensive performance optimizations in `provision-gameserver.sh`
- Ubuntu 24.04 support with auto-detection
- Memory optimizations: THP, KSM, compaction disabled
- Network optimizations: GRO/LRO/TSO disabled, conntrack bypass
- `ktp-chrt.timer` - Auto-applies real-time scheduling every 30 seconds

**v1.1.0:**
- LinuxGSM monitor bug fix documentation (HIGH PRIORITY)
- Ubuntu optimization research documentation

### Other Updates (Feb 1-6)

| Component | Version | Changes |
|-----------|---------|---------|
| KTPGrenadeLoadout | v1.0.5 | Batch spawn processing fix (196ms spike eliminated) |
| KTPHLStatsX | v0.2.5 | KTP_HALF_END handler for accurate H1 end_time |
| KTPCvarChecker | v7.12 | Emoji removal from headers, documentation cleanup |

### Codebase Review (Feb 1-6)

Systematic review across all 16+ KTP projects:
- Documentation cleanup: emoji removal from headers, stale version fixes
- Dead code removal and unused variable cleanup
- CLAUDE.md gitignore audit across all projects
- README/CHANGELOG consistency pass

### Feb 7-19: Frame Profiling & Lag Investigation

Deep investigation into recurring lag spikes reported by players during competitive matches. Built comprehensive profiling tools at the engine level.

**KTP-ReHLDS Frame Profiling:**
- 6-phase frame timing: read (SV_ReadPackets), phys (SV_Physics), misc1, send (SV_SendClientMessages), post, steam
- `[KTP_SPIKE]` log alerts when any phase exceeds configurable thresholds
- Per-opcode instrumentation for granular packet processing analysis
- SV_ParseMove CPU-time profiling to isolate per-client processing costs

**Engine Changes:**
- MAX_RATE raised from 100,000 to 1,000,000 in net.h (allows higher client rate settings)
- HLTV interp buffer reduced from 50ms to 15ms for lower latency spectating
- MAX_PROXY_UPDATERATE raised to 200

**Key Findings:**
- Discovered `clc_cvarvalue2` causing 160-185ms frame freezes (KTPCvarChecker bug - synchronous cvar queries blocking the frame loop)
- Steam API processing confirmed negligible (<0.055ms)
- Spikes are 100% in `read` phase (SV_ReadPackets) - single client packets taking 3-6ms to process
- `profiling-report.py` tool built for multi-server spike analysis across all locations

### Feb 17-19: New York & Chicago Deployments

Expanded server fleet with two new locations for scrim play.

| Server | IP | Hardware | Branding |
|--------|-----|----------|----------|
| New York 1-5 | `<NYC_GAME_IP>` | Baremetal | KTPSCRIM - New York 1-5 |
| Chicago 1-5 | `<CHI_GAME_IP>` | KVM VPS | KTPSCRIM - Chicago 1-5 |

- Total fleet: **25 game servers** across 5 locations (Atlanta, Dallas, Denver, New York, Chicago)
- 25 HLTV proxy instances on data server (ports 27020-27044)
- Full KTP stack deployment with clone-ktp-stack.sh provisioning
- LinuxGSM monitor bug patch applied to all new instances

### Feb 17: KTPAMXX v2.6.10 - plugin_init Memory Leak Fix

Critical extension mode bug where subsystem re-registration on every map change caused unbounded memory growth.

**Problem:** In extension mode, `plugin_init` re-registered all commands, forwards, events, log events, messages, and menus on each map change without cleanup. Growth rate: ~2ms per map change, reaching 107ms+ after 50 map changes.

**Two-pronged fix:**
1. `modules_callPluginsUnloading()` called before `plugin_init` - lets ReAPI clear hookchain vectors (100% plugin-owned)
2. Dedup-at-registration for all 7 subsystems: commands, SP forwards, multi-forwards, events, log events, messages, menus

**Result:** `plugin_init` flat at ~0.9ms regardless of map changes (120x improvement over post-leak state).

**Critical lesson learned:** No subsystem cleanup (`g_commands.clear()` etc.) is safe because C++ modules register state during `AMXX_Attach`. Dedup-at-registration is the correct approach.

### Feb 20-24: KTPMatchHandler v0.10.70-0.10.82

| Version | Key Changes |
|---------|-------------|
| v0.10.72-73 | Discord consolidated embeds with live-updating scores during match |
| **v0.10.74** | **Halftime changelevel watchdog** - fixes NY5 infinite changelevel loop |
| **v0.10.75** | **Menu crash fix** - ATL1 segfault from menu callback during map change |
| **v0.10.77** | **Discord curl use-after-free fix** - shared header slist across async requests |
| **v0.10.78** | **pfnChangeLevel rate limiting** - 6.8M daily log lines from changelevel spam |
| **v0.10.82** | **pfnChangeLevel debounce** - 26M+ calls reduced to 1 per intermission, 11 crashes fixed, ~10GB logs cleaned |

### Feb 20-24: Infrastructure Optimization

Comprehensive performance tuning across all bare metal servers.

**Rate Settings Standardized (all 25 servers):**
- `sv_maxrate 1000000` (was mixed values)
- `sv_maxupdaterate 120` (reverted from 200 - DoD client.dll clamps, breaks above 120)

**CPU Isolation & Pinning:**
- Kernel boot params: `isolcpus=2,3,5,6,7 nohz_full=2,3,5,6,7 rcu_nocbs=2,3,5,6,7`
- IRQ affinity steering to housekeeping CPUs 0,1,4 (bitmask 0x13) via rc.local
- Per-port CPU pinning: 27015→CPU2, 27016→CPU3, 27017→CPU5, 27018→CPU6, 27019→CPU7
- Chicago (4 vCPU, no isolcpus): 27015→1, 27016→2, 27017→3, 27018+27019→0
- `SCHED_FIFO` priority 50 (upgraded from `SCHED_RR` 20)
- `ktp-apply-chrt.sh` runs every 30s via `ktp-chrt.timer`
- `ktp-scheduled-restart.sh` applies pinning immediately after server start

**Result:** OS scheduling stalls reduced from 9,445 to 0.

### Feb 25-27: Systematic Bug Audit

**Phase 1 - Six Components:**

| Component | Version | Key Fixes |
|-----------|---------|-----------|
| **KTPAmxxCurl** | v1.3.0-1.3.1-ktp | `curl_get_response_body` native added, 4 bug fixes |
| **KTPAMXX** | v2.6.11 | SP forward dedup crash fix, null guards, infinite loop fix, bounds fix |
| **KTPCvarChecker** | v7.17 | Range enforcement fix (clamps to nearest valid bound instead of rejecting) |
| **KTPAdminAudit** | v2.7.5 | Changemap race condition fix, menu buffer size increase |
| **KTPHLStatsX** | v0.2.7 | 4 data integrity fixes: headshot flush timing, duplicate player handling, start_time accuracy, TK/suicide aggregation |
| **KTPHLTVRecorder** | v1.5.2 | HTTP response validation, auth header fix, demo cutoff fix |

**Phase 2 - KTPMatchHandler + Full Deploy:**

- **KTPMatchHandler v0.10.83:** Discord code extraction (~980 lines into helper functions), 6 bug fixes, ~165 lines dead code removed
- **KTPMatchHandler v0.10.84:** HTTP response validation for all curl callbacks, OT break state cleanup, additional dead code removal
- Full stack recompile + deploy to all 25 servers (325 file uploads via paramiko SFTP)

### Feb 27: Critical Crash Fix (Post-Deploy)

4 segfaults (3x New York, 1x Atlanta) traced to SP forward dedup parameter type mismatch in KTPAMXX `CForward.cpp`.

**Root Cause:** Same Pawn function registered as both a menu callback (`FP_CELL`) and a curl callback (`FP_STRING`). The dedup logic matched on function name alone, so when the curl callback fired, it found the menu forward (registered first) and passed a string pointer where an integer was expected. Integer menu selection value `1` cast to `char*` → `strlen(0x1)` → segfault.

**Fix:** Added `numParams` + `paramTypes` comparison via `memcmp` to both `registerSPForward` overloads. Forwards with the same function name but different signatures are now correctly treated as distinct forwards.

Rebuilt KTPAMXX v2.6.11, deployed to all 25 servers, verified stable.

### Other Updates (Feb 7-28)

| Component | Version | Changes |
|-----------|---------|---------|
| KTPHLTVRecorder | v1.5.2 | Demo cutoff fix, use-after-free fix, HTTP response validation |
| KTPCvarChecker | v7.17 | Fixed cvar polling, async enforcement, range correction |
| KTPAdminAudit | v2.7.5 | Changemap race condition, menu buffer increase |
| KTPAmxxCurl | v1.3.1-ktp | Response body capture native, 4 bug fixes |
| KTPHLStatsX | v0.2.7 | Headshot flush, duplicate players, TK/suicide aggregation |
| KTPInfrastructure | v1.4.0 | CPU isolation, per-port pinning, SCHED_FIFO 50 |
| KTPGrenadeLoadout | v1.0.5 | (unchanged) |
| KTPGrenadeDamage | v1.0.2 | (unchanged) |
| KTPPracticeMode | v1.3.0 | (unchanged) |

### Infrastructure Optimizations Applied

All bare metal servers (Atlanta, Dallas, Denver, New York) now have:
- Lowlatency kernel (1000Hz) + pingboost 2
- CPU mitigations disabled (`mitigations=off`)
- ALL C-states disabled (`max_cstate=0`)
- 25MB UDP buffers
- Real-time scheduling via systemd timer
- Persistent optimizations via `/etc/rc.local`
- **CPU isolation:** `isolcpus` + `nohz_full` + `rcu_nocbs` on game server CPUs
- **IRQ affinity:** All hardware interrupts steered to housekeeping CPUs (0, 1, 4)
- **Per-port CPU pinning:** Each game server instance pinned to a dedicated CPU core
- **SCHED_FIFO 50:** Real-time scheduling priority for all game server processes
- **ktp-chrt.timer:** Systemd timer re-applies CPU pinning + scheduling every 30 seconds

Chicago (KVM VPS, 4 vCPU) has all optimizations except `isolcpus` (insufficient cores) with adjusted CPU pinning layout.

---

## March 2026 - JIT & Code Review

**Focus: KTPAMXX Code Review, JIT Re-Enablement, Fleet-Wide Plugin Audit**

March centered on a comprehensive three-round code review of the KTPAMXX engine (the platform all plugins run on), producing 60+ fixes across all layers of the stack. The headline discovery was that JIT compilation had been disabled since the KTP fork was created — every plugin had been running through the slow C interpreter since launch.

### KTPAMXX v2.6.16-2.7.2 — Engine Code Review + JIT

**v2.6.16-2.6.18 (Mar 7-13):** Pre-review fixes including DODX pdata offset auto-detection rewrite (two-phase write-then-verify), halftime score zeroing fix (scores were being reset to 0 before KTPMatchHandler could read them), and DODX detection log spam cleanup.

**v2.7.0 (Mar 13) — Code Review Round 1 + JIT Re-Enablement:**

Three rounds of code review across the entire KTPAMXX codebase covering core runtime, module SDK, DODX module, and build system. All reviewed through the lens of extension mode operation (no Metamod).

| Category | Findings |
|----------|----------|
| Critical | 8 (7 fixed, 1 was not a bug) |
| Warning | 17 (12 fixed, 2 not bugs, 3 deferred) |

**JIT/ASM32 Re-Enablement (Critical #1):** The JIT compiler and x86 ASM dispatcher were disabled with a "KTP DEBUG" label since the initial fork to get extension mode working. All Pawn plugins had been running through the slow C interpreter since day one. Re-enabled native x86 JIT compilation and hand-optimized ASM dispatcher.

Measured impact — fleet-wide profiling data (~290k pre-JIT intervals vs ~65k post-JIT):
```
                    Before      After
Avg frame time      0.026ms     0.020ms   (-23%)
Worst spike         1.84ms      0.17ms    (-91%)
Min FPS floor       351         845       (+141%)
```

Other critical fixes: security hardening (`-fstack-protector-strong`, `FORTIFY_SOURCE=2`, full RELRO), module SDK double-free in `rewriteNativeLists`, stale frame callbacks after module detach, DODX weapon ID bounds checks, `C_ClientCvarChanged` player guard.

**v2.7.1 (Mar 13) — Code Review Round 2:**
5 criticals and 8 warnings. Key fix: **shot double-counting** — both button-state detection AND CurWeapon clip-decrement detection were running simultaneously, inflating HLStatsX accuracy stats since extension mode was enabled. Other fixes: SP forward null deref, `dod_weaponlist` OOB, event parser off-by-one, entity leak in `dodx_give_grenade`.

**v2.7.2 (Mar 13) — Code Review Round 3:**
CLogEvent last-char trim (silently dropped closing `"` on all DoD log events in extension mode), MessageHook_Handler null chain propagation, say/say_team prefix list separation.

### KTPAMXX — ClearPluginLibraries Crash Fix (Mar 14)

`.changemap` command intermittently crashed servers with segfault at page-aligned addresses. Core dump analysis revealed native function pointer `0xea35e000` pointed to `munmap`'d memory. Root cause: `ClearPluginLibraries()` freed executable thunk pages allocated by `register_native()` for cross-plugin natives, but `plugin_natives()` is never re-called during reload. Fix: removed `ClearPluginLibraries()` from the reload path.

### KTPMatchHandler v0.10.91-0.10.100

| Version | Key Changes |
|---------|-------------|
| v0.10.91 | Idle command hint (120s interval, suppressed during matches) |
| **v0.10.92** | **12 fixes**: OT tech budget persistence, auto-DC pause duration, stale state cleanup, pause warning timing |
| v0.10.93 | OT score display fix (`.score` showed swapped teams), auto-confirm leak |
| **v0.10.96** | **OT timing fix** (timelimit before restart), **roster SteamID exact match**, pause cache monotonic counter, roster buffer overflow fix |
| **v0.10.97** | **Deferred match start** — split ~160ms synchronous work into 3 phases across multiple frames |
| v0.10.98 | Discord channel routing (separate default channel for non-match notifications) |
| v0.10.99 | Deferred pending phase — confirm command frame reduced by ~15-20ms |
| **v0.10.100** | **Say hook fast path** — ordinary chat (~99% of say traffic) returns after reading 4 bytes |

### Fleet-Wide Plugin Code Review (Mar 14)

Systematic security/correctness review of all KTP plugins. Seven plugins scanned clean, three required fixes:

| Plugin | Version | Fixes |
|--------|---------|-------|
| KTPFileChecker | v2.4 | Command injection via player names in `server_cmd("say")`, task ID collision |
| KTPGrenadeLoadout | v1.0.6 | `log_amx` format string vuln, map change state reset, task ID safety |
| KTPPracticeMode | v1.3.1 | Task ID raw player ID → constant offset |

### Other Component Updates (Mar 7-14)

| Component | Version | Key Changes |
|-----------|---------|-------------|
| **KTPAmxxCurl** | v1.3.4-1.3.5-ktp | In-flight AMX validity checks, `CURLOPT_COPYPOSTFIELDS` auto-upgrade for async, deferred cleanup, 64KB response cap |
| **KTPCvarChecker** | v7.18-7.20 | Enforcement accuracy (rate limiter was dropping legitimate events), deferred enforcement queue, Discord task leak (doubled notifications) |
| **KTPAdminAudit** | v2.7.9-2.7.11 | Slot recycling TOCTOU fix (validates SteamID at execution), deferred ban file flush, task ID safety |
| **KTPHLTVRecorder** | v1.5.3-1.5.4 | Second half demo cutoff fix, delayed recording task ID, 35s recovery delay (was 5s), concurrent `.hltvrestart` fix |
| **KTPGrenadeDamage** | v1.0.3 | TK damage incorrectly reduced by damage reduction setting |
| **KTP-ReHLDS** | v3.22.0.908-909 | Spawn sub-phase profiling (`[KTP_SPAWN]`, `[KTP_WRITESPAWN]` log lines for HLTV connect overhead diagnosis) |
| **ktp_discord.inc** | v1.3.4 | Embed description truncation fix (383→2200 char buffer), payload buffer 1024→3072 |
| **KTPHLStatsX** | v0.3.0-0.3.2 | Major performance optimizations (drain-then-process UDP, batched frag UPDATEs, event queue 10→100), per-half stat breakdown, headshot tracking fix |
| **KTPInfrastructure** | v1.4.1-1.5.0 | Variable server count support (`--num-servers`), co-located HLTV (`--with-hltv`), `noatime` mount option, CPU pinning audit fixes |
| **KTPFileDistributor** | v1.1.1 | Shutdown Discord notification now uses embed format |

### Infrastructure Updates (Mar 11)

- **New York & Chicago rebranded** from "KTPSCRIM" to "KTP" with join password "KTP"
- **CPU isolation layout updated** on all baremetals: `isolcpus=2,3,4,5,6,7` (was 2,3,5,6,7), IRQ affinity bitmask 0x03 (was 0x13), game server pinning: 27015→CPU2, 27016→CPU5, 27017→CPU4, 27018→CPU3, 27019→CPU7 (HT-aware)
- All 5 locations rebooted with updated kernel parameters

### Mar 16-19: KTPMatchHandler v0.10.101-0.10.103

| Version | Key Changes |
|---------|-------------|
| **v0.10.101** | **Round-state filtering for HLStatsX** — hooks `RoundState` message to pause DODX stats during freeze periods, eliminating ~1% phantom kill over-counting. Three-layer defense: DODX native, log events, event-driven match context setup with 5s timeout |
| **v0.10.102** | **Periodic score save fix** — 30s repeating task was silently dying after initial one-shot due to SP forward dedup sharing the same forward handle. Split into separate one-shot/repeating functions |
| v0.10.102 | **HLTV recording fix** — Practice Mode hostname suffix broke match ID extraction, causing space in demo filename that HLTV rejected |
| v0.10.102 | **Phase 0 frame stall reduction** — Deferred roster snapshot + hostname update to Phase 2, saving ~25-60ms from `.ready` command frame |
| **v0.10.103** | **Timelimit expiry during ready-up fix** — If `mp_timelimit` expired during pending state, changelevel hook blocked indefinitely; game DLL logged `"TeamName" scored` every frame (~2000 lines/sec). NY1 incident: 35M scored lines, 5.4GB logs over 11 hours. Now detects and allows map change |

### Mar 19: KTP-ReHLDS v3.22.0.910

- Raised `sv_unlagsamples` cap from 16 to 64 (full `SV_UPDATE_BACKUP` frame buffer). At 1000Hz, the old 16-sample cap only covered 16ms of ping history — insufficient for meaningful smoothing
- Scaled jitter detection window in `SV_CalcClientTime()` to match the averaging window

> **⚠️ RETRACTED 2026-06-11:** the premise above was wrong — `cl->frames[]`
> advances per CLIENT PACKET (~100/s), not per server frame, so high sample
> counts meant ~200ms of smoothing and a 20-packet-wide jitter guard that
> silently returned zero lag compensation after a single ping spike. The
> fleet runs `sv_unlagsamples 1` (engine default) since 2026-06-11. Do NOT
> re-raise it based on this entry — see root CLAUDE.md § Lag Compensation
> Config + memory `perf-audit-2026-06-11-findings`.

### Mar 17: KTPHLTVRecorder v1.5.5

- Recording verification with in-game chat feedback after `record` command
- Curl timeout for record commands increased from 5s to 8s
- HLTV API updated to v2.1

### Mar 23-26: KTPMatchHandler v0.10.104-0.10.110

| Version | Key Changes |
|---------|-------------|
| **v0.10.104** | **Periodic score save caused 5.1ms inter-frame gaps** every 30s on isolated CPUs from `log_amx()` filesystem I/O. Increased interval to 120s, skip I/O when scores unchanged |
| **v0.10.105** | **`.scrim` duration menu** — scrims now offer 20min/15min selection like `.12man`. **Queue ID 60s auto-timeout** — prevents stuck 1.3 Community input flow. Discord embed buffer 2048→4096 for 12-player rosters. Negative 2nd-half score clamping. OT round limit (31) now fires match end forward. OT score display fix for Discord embeds. O(n²) `strlen` eliminated in roster builds |
| v0.10.106 | **`msg_TeamScore` early exit** — hoisted `!g_matchLive` guard before all work, eliminating processing during ~9000/sec intermission storm. Removed debug `log_ktp` calls from message handler and Discord routing |
| v0.10.107 | **Score tracking regression fix** — v0.10.106 early exit blocked score tracking during intermission when final TeamScore messages arrive |
| v0.10.108 | Halftime score save fix — removed `update_match_scores_from_dodx()` call (wrong diagnosis, see v0.10.110) |
| v0.10.109 | Diagnostic logging for score tracking (`PERIODIC_SCORE_DEBUG`, `HALFTIME_SCORE_DEBUG`) |
| **v0.10.110** | **Score persistence root cause found** — `dod_get_team_score()` returns 0 in extension mode because DODX's `Client_TeamScore` message handler never receives TeamScore messages. Switched to `dodx_get_team_score()` which reads directly from gamerules memory. Removed incorrect v0.10.108 fix and v0.10.109 diagnostics |

### Mar 24: KTPAMXX v2.7.4

| Fix | Details |
|-----|---------|
| **Message Hook RemoveHook wrong index** | `m_Forwards.remove(forward)` removed at position `forward` (SP forward ID) instead of position `i` (matched entry). Stale forward IDs accumulated every map change cycle |
| **Client_ObjScore stale player pointer** | Static `CPlayer*` used across message parse states without revalidation — freed edict between states corrupted memory |
| **PreThink fallback init removed** | `ENTINDEX()` engine call during early init replaced with hard guard |
| **CPlayer::Disconnect missing edict free check** | `ignoreBots(pEdict)` dereferenced freed entity flags during crash sequences |
| **Event/LogEvent dedup O(n) eliminated** | Added `m_HandleId` field for O(1) handle lookup during dedup |
| **Rank save skipped in extension mode** | Unnecessary file I/O during `ServerDeactivate` |
| **CTaskMngr::startFrame use-after-realloc** | Cached task reference invalidated if callback called `set_task()` → vector reallocation |
| **`dodx_set_stats_paused` native added** | Allows plugins to pause/unpause DODX stats collection (used for round-freeze filtering) |

### Mar 24: KTP-ReHLDS v3.22.0.911-912

**v3.22.0.912 — Profiler overhead optimization:**
- Physics sub-phase timing (separates `pfnStartFrame` from entity loop)
- Per-client send timing (identifies worst client per frame)
- Double `Sys_FloatTime()` in SV_RunCmd boundaries eliminated
- 10 unconditional global writes gated on profiling flag (10,000 cache-dirtying writes/sec eliminated on production)
- Cvar dereference consolidated into single `g_ktp_profiling_enabled` global (10,000+ reads/sec eliminated)
- Steam/frame-end profiling blocks merged (redundant syscall removed)

**v3.22.0.911 — Profiling accuracy + pause efficiency:**
- Pause force-send limited to clients with pending data (was forcing ALL clients every frame at 1000Hz)
- Rate limiter clock source unified (`Sys_FloatTime()` everywhere)
- Double `Sys_FloatTime()` eliminated in per-packet profiling
- String command rate limiter bypass scoped to current client only
- Interframe average now uses dedicated frame counter

### Mar 24: Fleet-Wide Plugin Hardening Pass

Systematic correctness review and performance optimization across all KTP plugins:

| Component | Version | Key Changes |
|-----------|---------|-------------|
| **KTPCvarChecker** | v7.21-7.22 | Trie-based cvar lookup (performance), `rate` locked to exact 100000, `cl_updaterate` max lowered to 120, `ex_interp` range adjusted 0.01-0.05, `lightgamma` floor corrected, `cl_smoothtime` enforcement removed |
| **KTPFileChecker** | v2.5 | Server broadcast no longer reveals file paths/SteamIDs, `.mdl` case-sensitive compare, `MAX_FILENAME_LEN` 64→128, `plugin_end` cancels pending Discord instead of flushing |
| **KTPAdminAudit** | v2.7.12 | Ban duration menu shows wrong name if target disconnected (fixed), `task_flush_banlist` accumulation guard, changelevel hook blocked match-end changelevel during countdown (fixed) |
| **KTPPracticeMode** | v1.3.2 | `client_death` clears noclip engine state, hostname restore race fix (1.5s vs 0.5s), British team support in `.grenade`, repeating task accumulation guard, hostname buffer 64→128 |
| **KTPHLTVRecorder** | v1.5.6 | Delayed stop preservation fix, `init_curl_headers` use-after-free fix, `g_hltvApiUrl` buffer 128→256, dead port validation guard removed |
| **KTPAmxxCurl** | v1.3.6-ktp | `curl_global_cleanup` leak on detach, `curl_formadd` params array bounds fix, `OnAmxxDetach` timeout using wall-clock timing, `CurlReset` re-binding WriteCallback |

---

---

## April 2026 - Engine Threading, JIT Activation, Stack Expansion

**Focus: Engine threading (917-920), JIT re-enablement, three new stack components (KTPAntiCheat / KTPAdminBot / KTPProfileAggregator), AntiCheat integration phases 1-5 + 8.x, ktp_version_reporter shared include rolled out across all 9 KTP plugins.**

The month started with the Apr 14 full-stack optimization pass (work for which was largely completed in March's continuous code-review effort) and ended with the JIT A/B verdict on Apr 25 confirming the fleet-wide debug-flag strip's predicted ATL:27016 σ normalization. Three previously-undocumented components shipped publicly this month — see component-overview sections below the chronological entries.

### Apr 3-5: KTPMatchHandler v0.10.111, KTPPracticeMode v1.4.0, KTPAMXX v2.7.5-2.7.6

| Version | Key Changes |
|---------|-------------|
| **v0.10.111** | **Pause chat relay fix** — `handle_pause_chat_relay` was silently broken by KTPAMXX's command registration dedup system. `registerCommand()` dedup prevents same plugin from registering two handlers for "say" — merged relay logic into `cmd_say_hook` and `cmd_say_team_hook` |
| **KTPAMXX v2.7.5** | **DODX extension mode player init** — `g_pFirstEdict` NULL on first map (SV_ActivateServer hook registered too late). Fallback `INDEXENT(0)` init. Also: `isModuleActive()` gate moved after player init in PreThink |
| **KTPAMXX v2.7.6** | **Discord TLS handshake fix** — 164ms freeze on first Discord notification. Added connection keepalive, DNS caching, prewarm health check |
| **KTPPracticeMode v1.4.0** | **`.grenade`, `.noclip`, explosion refill fixed** — all broken by DODX CPlayer not initializing on first map. `.grenade` now always calls `dodx_give_grenade` + `dodx_set_grenade_ammo` + `dodx_send_ammox` (game removes weapon entity when last grenade thrown) |

### Apr 13: KTP-ReHLDS v3.22.0.913 (Background Steam Thread)

Steam API calls (`SteamGameServer_RunCallbacks` and `GetNextOutgoingPacket`) moved to a dedicated background thread via lock-free SPSC ring buffer. Previously blocked the main game thread for 3-13ms every 100ms. Now `steam=0.000ms` across all servers. Frag update interval increased from 1s to 5s.

### Apr 14: Full Stack Optimization Pass

#### KTP-ReHLDS v3.22.0.914-916

| Version | Key Changes |
|---------|-------------|
| **v914** | **Lag compensation per-packet** — `SV_SetupMove`/`SV_RestoreMove` moved from per-cmd (SV_RunCmd) to per-packet (SV_ParseMove). ~90% reduction in lag comp overhead. **Entity early-break** in SV_SetupMove. **Nodelta during pause** limited to 3 transition frames. **IPTOS_LOWDELAY** always-on. Compiler: `-march=ivybridge -flto -fno-math-errno` |
| **v915** | **REHLDS_OPT_PEDANTIC re-enabled** with wallbang-safe overrides — `shouldCollide()` kept early, `AddToFullPack` pre-filter removed. Enables: iterative BSP traversal, model hash map, delta JIT, challenge circular buffer, usercmd delta caching, packet entity pre-allocation |
| **v916** | Per-frame cvar caching (`sv_timeout`) |

#### KTP-ReAPI v5.29.0.364-ktp

Compiler optimizations: `-march=ivybridge -flto -fno-math-errno`.

#### KTPAMXX v2.7.7-2.7.9

| Version | Key Changes |
|---------|-------------|
| **v2.7.7** | Compiler: `-O3` (was `-O2`), `-march=ivybridge`, `-flto`, `-fno-math-errno` |
| **v2.7.8** | `g_putinserver` vector → `uint32_t` bitmask. Module frame callback length cache. DODX TraceLine `strcmp` → `ALLOC_STRING` integer comparison |
| **v2.7.9** | Event vault pre-allocation (no dynamic growth). `WeaponsCheck` XOR + `__builtin_ctz` (42 iterations → ~2-3). Grenade linked list → 32-entry fixed pool |

#### KTPAmxxCurl v1.3.7-ktp

CMake migration (replaced Premake5). Compiler optimizations. 5 bug fixes: `strcpy` overflow, memory leak catch-all, `SetSock` UB (exception in libcurl callback), `AddCurl` exception safety, detach busy-spin. **Critical: missing `amx_curl_callback_class.cc` in CMakeLists.txt caused `TryInterrupt` undefined symbol — curl module failed to load, breaking all plugins using `ktp_discord.inc`.**

#### KTPMatchHandler v0.10.112

OT scores buffer overflow: `ot_scores[256]` too small for `MAX_OT_ROUNDS` (31) × ~12 bytes = 372 bytes. Increased to 512. Triggered in extended OT (round 16+).

#### KTPFileChecker v2.6

Discord slot reuse race condition (compare authid not slot ID). Log message buffer 256→512. Discord truncation `pos +=` fix.

#### KTPFileDistributor v1.1.2

`ChangeDebouncer` `async void` → `async Task` (crash prevention). `BuildRemotePath` path traversal rejection. `EnsureRemoteDirectoryExists` specific exception catching.

#### Profiler Results (Post-Optimization)

Average frame time: **0.012ms** (12 microseconds). Server FPS: 980+. Steam: 0.000ms. 2 spikes in 5.5 hours (kernel scheduling). Interframe jitter: avg 1.007ms, peak 1.134ms. **98.8% of each frame is idle.**

### Apr 17: KTP-ReHLDS v3.22.0.917 — Spike-Frame Phys Sub-Phase Instrumentation

A 158ms physics-phase spike on ATL2 during a 3-cap of Town Square exceeded what `[KTP_SPIKE]` could break down — the periodic `phys_detail` log was sampled on its own interval, stale by spike time. v917 adds a new `[KTP_SPIKE_PHYS]` alert that fires *on the spike frame* with per-frame sub-phase times: `startframe` (`pfnStartFrame()` work — game-DLL entity spawns, score cascade), `entloop` (per-entity physics iteration), and `paused_startframe`/`paused_hud` (pause-path sub-phases). Next >50ms phys spike points directly at the fix location (game DLL vs engine vs pause state). Fleet promotion on Apr 21 — see infrastructure entry below for the side story.

### Apr 18-19: KTPMatchHandler v0.10.113

Match-start `.ready`/`.rdy`/`.confirm` opcode spikes of 140-162ms were traced to synchronous `exec_map_config()` + `mp_clan_restartround 1` + `server_exec()` firing inside the chat-command handler's return path. v0.10.113 deferred these to a +0.05s task (`task_apply_match_config_and_start`) — config/restart work runs on its own frame instead of blocking the player's packet dispatch. Worst case (NY1 15:10, NY1 16:23) collapsed to single-digit ms. **Caveat: the defer only covers `will_start=1` match-start path; mid-count `will_start=0` `.rdy` spikes persisted, prompting the 0.10.114 probe a week later.**

### Apr 20: KTPPracticeMode v1.4.1

Diagnostic `log_amx` instrumentation in `dod_grenade_explosion` and `cmd_grenade` capturing entry state (`id / wpnid / practice-mode-flag / connected / alive`) and refill returns (`dodx_give_grenade()`, `dodx_set_grenade_ammo()`, `dodx_send_ammox()`, computed `ammoSlot`). Targets the 2026-04-17 ATL2 grenade auto-refill regression whose cause is still unknown. Low log volume (only fires during active practice mode), kept permanent for any future practice-mode diagnostic. Awaiting next organic reproduction.

### Apr 18-21: Fleet Configuration & `.new`-swap Implementation

| Change | Detail |
|---|---|
| **`sv_allow_dlfile "0"` fleet-wide** | Eliminates 2+-second server-wide stall when clients fall through FastDL to engine-fragment download. ReHLDS's reject-before-file-read short-circuit was already coded; just unreachable at default `1`. Applied to `dodserver.cfg` on all 25 instances. |
| **`ktp-scheduled-restart.sh` `.new`-swap finally implemented** | Documented in CLAUDE.md / MEMORY.md since February but **never actually shipped** — both deployed script + `.example` template had no `.new`/`swap`/`mv` handling. Discovered when the 917 engine `.new` files staged 2026-04-20 did not activate at the 03:00 ET 2026-04-21 auto-restart despite a clean restart run. Fix landed `e0d571c` (Apr 21 17:00 ET) — actual swap block between stop and start phases, covering `serverfiles/*.new`, `addons/ktpamx/dlls/*.new`, `addons/ktpamx/modules/*.new`. Verified Atlanta first, then rolled to Dallas/Denver/NY/Chicago sequentially. |
| **917 fleet promotion (Apr 21-22)** | All 24 active instances confirmed on 917 post-rollout (Chicago 27019 remains intentionally `.ktp-disabled`). |

### Apr 22: HPAK Crash Day (KTPAMXX v2.7.12 + KTP-ReHLDS v3.22.0.918) — Major Incident

Starting ~15:40 ET, a fleet-wide segfault pattern emerged that consumed most of the day to root-cause and fix. In parallel, the engine threading work filed as a 917 follow-up shipped as 918.

**Symptom:** 15 segfaults across the fleet over two days (ATL ×4 on Apr 21 evening, DEN ×1 on Apr 19, **NY ×10 on Apr 22**). Pattern: `Segmentation fault (core dumped)` correlated with heavy player traffic. Bug only triggers on populated servers — NY took the hit because NY was the active-play host. Multiple instances crashed in minutes-wide clusters, not random.

**Pre-condition: enabling core dumps fleet-wide.** Apport had been intercepting cores via its pipe handler (`kernel.core_pattern = |/usr/share/apport/apport ...`) and silently dropping them. Set `kernel.core_pattern = /tmp/core.%e.%p.%t` runtime + persistent `/etc/sysctl.d/99-ktp-coredump.conf` on all 5 hosts (Denver was already correct; ATL/DAL/NY/CHI had apport drift). RLIMIT_CORE was already unlimited via systemd. **First useful core dumps captured within hours of enablement** — led directly to the 2.7.12 root-cause diagnosis.

**Diagnosis path:** First three crashes caught (ATL 27017 @ 20:06, ATL 27015 @ 20:11, ATL 27019 @ 20:13), 240-280 MB cores. `gdb` resolved through `CSPForward::execute` at `KTPAMXX/amxmodx/CForward.cpp:305`. Main thread inside libc's SSE-accelerated `strlen()` (`movdqu (%edi), %xmm1`) on bogus pointer `0x3f145406` — classic use-after-free.

**Root cause:** `CForward::execute()` and `CSPForward::execute()` had a defensive check that rejected `NULL` and pointers `< 0x1000` before calling `strlen()` on `FP_STRING` / `FP_STRINGEX` parameters. Caught NULL/zero-page derefs, but not high-value integers reinterpret-cast as pointers. A scheduled AMX task fired after its backing memory was freed — the cell value stored in task params became an arbitrary integer like `0x3f145406`, passed the `< 0x1000` check, pointed to an unmapped page, and libc's `strlen` SSE loop SEGV'd on the first 16-byte load.

**Fix (KTPAMXX 2.7.12):** New helper `amxx_is_string_ptr_readable()` combines old NULL/low-page check with `mincore()` syscall to verify the containing page is mapped. Applied to all four vulnerable sites (2 read paths + 2 `FP_STRINGEX` writeback paths — the writeback paths were caught by the `ktp-code-review` agent during review; initial patch only covered reads). Built, staged, deployed fleet-wide in ~5 min via parallel SSH rollout. **0 crashes** in the following hour of heartbeat monitoring.

**`sv_send_logos "0"` hotfix** (parallel theory before gdb landed on CForward): kept in place even after the AMXX fix as defensive hardening — HPAK code path still has a latent bug whose repro path we now have core-dump infrastructure for. The 2.7.12 fix proved the real crash was AMXX, but `sv_send_logos 0` stays cosmetic-only (players don't see each other's spray/logo decals; competitive play unaffected) until the HPAK path soaks clean post-920.

**KTP-ReHLDS 3.22.0.918 — engine threading (canary on ATL 4+5):**

| Change | Detail |
|---|---|
| **E1: Steam 5s-timer → background thread** (`sv_steam3.cpp`) | The 5s block calling `SetMaxPlayerCount`/`SetServerName`/`BUpdateUserData` etc. inline on the game frame was the residual `steam=3-6ms` spike source post-913 (~26% of fleet `[KTP_SPIKE]` volume). Now: main thread snapshots state (~20µs), atomic flag flips, existing Steam background thread picks up within its 50ms cycle and publishes off-main. Critical `ktp-code-review` catch: must use `steam->BUpdateUserData()` directly — the `REHLDS_FIXES` helper routes through `m_Steam_GSBUpdateUserData` hookchain that plugin handlers (KTP-ReAPI → AMXX) use main-thread-only state in. |
| **E2: Con_DebugLog persistent fd** (`sys_dll.cpp`) | Stock opened/wrote/closed `qconsole.log` per log line (3 syscalls per line). Under `-condebug` + `mp_logecho=1` (default for HLStatsX tailing), hundreds of `open`/`close` per second. Now caches `FILE*`, flushes after each write to preserve tail-reader semantics. Incidentally fixes a latent Windows crash from missing `_open` return check. |
| **ProcessConsoleInput rate-limit** (`sys_ded.cpp`) | Stock called `ProcessConsoleInput` every iteration (→ `kbhit()` → `select()` syscall per iter). Under never-sleep pingboost (100k+ iter/sec), that syscall alone was **57% of CPU in kernel mode**. Rate-limited to 50ms (20 polls/sec) via `CLOCK_MONOTONIC`. Post-fix CPU split on never-sleep mode went from 43% usr / 57% sys → 99.67% usr / 0.33% sys — **172× syscall reduction**. Admin console latency unchanged in practice; pingboost 2-3 unaffected (already slept between iterations). |
| **Host_FilterTime 1ns tolerance** (`host.cpp`) | Check is now `(1.0/fps) - 1e-9 > realtime - oldrealtime` instead of bare `1.0/fps > ...`. IEEE 754 double comparison on the boundary was non-deterministic, rejecting ~2% of frames and capping FPS at ~979 in abs-time sleep experiments. 1ns tolerance beats the boundary while staying 1000× smaller than the double-precision ulp at 0.001. |
| **New `-pingboost 4` (never-sleep mode)** | Opt-in cmdline. `Sys_Sleep` is a no-op, main loop spins, `Host_FilterTime` rate-gates frame execution. Reaches true ~999 fps at `sys_ticrate 1000` (vs the ~977 structural ceiling of `-pingboost 2`) at the cost of **100% CPU per instance**. Existing `-pingboost 2` stays fleet default (977 fps at ~1-3% CPU is the better trade for most deployments). |
| **Abs-time `Sleep_BusyWait` (dropped)** | Full day of iteration on a hybrid mode targeting the 1000Hz grid precisely (sleep most of ms, busy-wait last ~200µs). Three attempts topped out at ~979 fps due to a kernel HZ-tick edge case in `nanosleep` causing occasional multi-millisecond overshoots. Dropped from the release. |

918 staged fleet-wide as `.new`; 23 instances pending 03:00 ET auto-swap. ATL 27018 + ATL 27019 activated immediately with `-pingboost 4` set in their dodserverN.cfg overrides — observable 100% CPU per instance confirmed.

### Apr 22: Fleet Kernel Upgrade — 6.8.0-100/101-lowlatency → 6.8.0-110-lowlatency

All 5 game hosts rebooted onto 6.8.0-110-lowlatency (skipped -106/-107). Each host carried 56-69 pending package upgrades; `apt-get upgrade` applied all of them before the reboot. Post-reboot state preserved correctly: CPU governor `performance`, isolation cmdline (isolcpus / nohz_full / rcu_nocbs / max_cstate=0 / mitigations=off), `ktp-chrt.timer` reapplied SCHED_FIFO 50 within 5 min, all sysctls held, all rc.local tuning held.

**Operational quirks surfaced:** Chicago VPS took ~30 minutes to return (vs ~60s baremetals — root cause not confirmable without Akamai console access; eventually came back cleanly). Port 27015 monitoring-lock missing after reboot — `dodserver monitor` treats it as "intentionally stopped" because the lockfile isn't recreated through any non-START/RESTART path. Workaround: manual `./dodserver start` on 27015 after each reboot. Atlanta `6.14.11-psycachy` test kernel purged (was sitting at top of GRUB submenu by version sort; explicit `grub-set-default "1>2"` used during reboot to force -110-lowlatency entry).

### Apr 23: KTP-ReHLDS v3.22.0.919-920, KTPAMXX v2.7.13, KTPMatchHandler v0.10.114, JIT Activation

Single bundled release for the 03:00 ET 2026-04-24 auto-swap.

**KTP-ReHLDS 3.22.0.919 (frame-efficiency + Linux NET_ThreadMain + Stage C experimental):**
- Hoisted `host_limitlocal.value` + `sv_failuretime.value` out of `SV_SendClientMessages` per-client loop (cvars only change via console, never mid-frame). ~120ns/frame eliminated.
- Replaced 4 sub-function reads of `ktp_profile_frame.value` with the `g_ktp_profiling_enabled` global already written once per frame in `SV_Frame_Internal`.
- Replaced 4 `Cvar_VariableString("hostname")` hash-table lookups with direct `host_name.string`.
- HPAK `FS_Read(NULL)` defensive fix (`hashpak.cpp`) — dormant SEGV-on-OOM site. Trivial one-line `break` in alloc-failure branch.
- Linux `NET_ThreadMain` port (`net_ws.cpp`) — ports the Windows `-netthread` receive-pre-queue thread to Linux. Off by default; mutually exclusive with `-pingboost 3`. Not flipped on for any fleet instance yet — profiler hasn't shown read-phase burst-traffic spikes that would motivate enabling it.
- **Stage C main-loop frame-boundary rewrite (experimental, opt-in `-absgrid`):** `clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME)` against a 1ms grid. Goal: ~999 fps at baseline CPU. Result on ATL 27019 canary: **643 fps / 1.53ms interframe / recurring 5ms peaks** at 2.8% CPU — kernel waking the SCHED_FIFO thread at ~500µs avg latency from hrtimer-fire even on isolcpus + nohz_full + max_cstate=0. Idle-CPU exit latency appears to be the floor. Gated behind `-absgrid` so plain `-pingboost 2` keeps the proven `Sleep_Select` path; research code retained for future kernel experiments.
- **Canary topology:** ATL 27018 → reverted to fleet-default `-pingboost 2`. ATL 27019 → `-absgrid` research slot. NY 27019 → new perpetual `-pingboost 4` canary (never-sleep, 999 fps @ 100% CPU).

**KTP-ReHLDS 3.22.0.920 (HPAK defensive hardening):** 3 SEGV-on-OOM sites in HPAK customization-download path, all guarded under `REHLDS_FIXES`:
- `Mem_ZeroMalloc` NULL-safety (`mem.cpp`) — universal fix benefiting every caller across the engine
- `HPAK_GetDataPointer` directory alloc NULL guard (`hashpak.cpp:104-117`)
- `HPAK_ResourceForHash` directory alloc NULL guard (`hashpak.cpp:666-677`)

5 more `Mem_Malloc + Q_memset` patterns in less-hot upload/admin paths held for follow-up release (now landed as 921 — see below).

**KTPAMXX 2.7.13 — DODX forwards-stall fix (Jimmy's PR #4):** @JimmyLockhart65616 filed a clean diagnosis: every DODX-forward-based event (kill, damage, prone_change, player_spawn, player_team_change, flag_captured, player_score) had been going silent within hours of restart on all three matchday hosts (DEN5, ATL1, NY1). Root cause: two chained bugs in `modules/dod/dodx/moduleconfig.cpp`:
- **Bug #1** — `DODX_OnSV_ActivateServer:1160` used `!FNullEnt(pWorld)`. `FNullEnt(edict 0)` returns TRUE because edict 0 IS the world entity. Same issue 2.7.5 fixed in `DODX_SetupExtensionHooks` but missed here. Every map change's `g_pFirstEdict` init was silently skipped.
- **Bug #2** — `DODX_OnPlayerPreThink:947-948` had no recovery. 2.7.4 replaced the `ENTINDEX()`-based fallback with a hard `return`. Once per-map init failed for any reason, forwards stayed silent until plugin re-attach.

Live `restart` on ATL1 confirmed attach-time fallback was what propped the stack. **Side-effect:** HLStatsX rankings and match records from 2026-04-05 (when 2.7.5 introduced the incomplete FNullEnt fix) through 2026-04-24 activation are incomplete. Events were never logged in the first place — no DB fix-up planned. Operator awareness item.

**KTPMatchHandler 0.10.114 — cmd_ready 5-helper profiling probe:** Fleet telemetry since 2026-04-17 showed recurring ~163ms `cmd_ready` spikes on the `will_start=0` mid-count `.rdy` path (6 events on NY2/NY3 clustered at 163ms ± 0.5ms). 0.10.113's defer only covered `will_start=1`. Source audit ruled out Discord; tight clustering smelled like a deterministic blocking call. Split `cmd_ready` into 5 public helpers (`_cmd_ready_prechecks`, `_cmd_ready_identity`, `_cmd_ready_track_captain`, `_cmd_ready_update_roster`, `_cmd_ready_broadcast`) so AMXX's function-level profiler names the culprit stage on the next spike. **Important caveat:** AMXX's per-function profiler is gated on the `debug` flag — which got stripped fleet-wide tonight. The probe's per-helper warnings won't fire post-JIT-restart unless `debug` is selectively re-added.

**Fleet-wide JIT activation (`debug` flag stripped):** Discovered from `modules.cpp:191-256` that **`debug` on a plugin in plugins.ini explicitly clears `AMX_FLAG_JITC`**. Every KTP plugin had `debug` set — ~9 plugins × 25 instances = 225 instances of interpreted Pawn execution on hot paths since extension mode was enabled. Python+SFTP regex transform stripped `debug` from every KTP plugin line in `plugins.ini` across all 25 instances, preserving `KTPHudObserver.amxx debug` on the three instances running cadaver's canary plugin (ATL:27015, DEN:27019, NY:27015). Backups saved as `plugins.ini.debugflag-bak-20260423` on each instance. Activates at 3 AM ET 2026-04-24 (KTPAMXX re-reads `plugins.ini` on server start).

**Pre-JIT FPS baseline captured:** 127,543 `[KTP_PROFILE]` fps samples → `KTPInfrastructure/monitoring/fps_baselines/fleet_fps_2026-04-23_pre-jit.json` for tomorrow's A/B comparison. Fleet p50=978.2, σ=13.65. Per-host σ tightest → widest: Dallas 7.96, Denver 8.89, NY 10.31, Chicago 15.09 (VPS floor), Atlanta 17.44 (inflated by ATL:27016 at σ=30.74 min=842 — flagged anomaly).

**`ktp-scheduled-restart.sh` — `-monitoring.lock` belt-and-suspenders fix:** Long-tracked TODO. After full OS reboot, port 27015 needed manual `./dodserver start` because LinuxGSM's monitor cron treated it as "intentionally stopped" when the lockfile was absent. Root-caused: `command_stop.sh:402` deletes the lockfile when `firstcommandname == "STOP"`; `command_start.sh:170` creates it only when `firstcommandname == "START" | "RESTART"`. Any out-of-flow start path leaves the lockfile absent. **Originally presented as 27015-specific but is port-agnostic** — found DAL:27015 in the broken state mid-investigation. Patched all 5 hosts: after each successful start, create `$SERVER_EXEC-monitoring.lock` with `date +%s` if missing. Idempotent.

### Apr 23 (later): Held-on-main engine releases (not fleet-deployed)

Two cleanup releases landed on `main` but were deliberately held out of the 24h bundle. Both committed; bundle into a future fleet release once 920 has soaked clean.

| Version | Detail |
|---|---|
| **3.22.0.921** | 5 additional `Mem_Malloc + Q_memset` SEGV-on-OOM sites in `hashpak.cpp` (less-hot upload/admin paths) hardened the same way as 920. Committed as `8f616a6`. |
| **3.22.0.922** | Two zero-risk `SV_Physics` entity-loop micro-hoists: `gGlobalVariables.force_retouch` cached as `const bool` before the loop; `g_psvs.maxclients` cached as `const int`. ~5-15ns/entity/frame, ~0.4-1.2µs/frame at peak. Free cleanup matching the existing 916/919 hoist patterns. Committed as `2c9f26c`. |

### Apr 24 03:00 ET — FLEET-WIDE OUTAGE from `.new`-swap losing `+x` bit

**Total outage window: 5h45m.** 03:00-08:48 ET — fleet down. Matchday hours unaffected (overnight low-traffic), but any player attempting to connect saw all 24 active KTP instances offline.

**Root cause:** `ktp-scheduled-restart.sh`'s `.new`-swap loop did `mv -f "$new_file" "$target"`. SFTP uploads with default umask produce mode `644` (no execute bit). When `mv -f` moves a 644 file on top of a 755 target, Linux preserves the source's permissions — post-swap target is 644. `hlds_linux` and `engine_i486.so` silently lost `+x`. `./dodserver start` runs `./hlds_linux` under `tmux`; with no `+x`, exec fails with `Permission denied`, tmux exits immediately, LinuxGSM reports the opaque `Unable to start NOT SET` error.

The bug was **latent in the swap script from 2026-04-21** (commit `e0d571c`). Three weeks of testing wouldn't have caught it because the failure required SFTP-uploaded files (umask 022) AND the auto-swap path running. First "cold boot" of both conditions was this morning.

**Detection was the second failure.** Monitor cron produced ~30,000 "FAIL to start" log lines over 5h45m — none surfaced as alerts because Netdata / Discord plumbing was only wired to server-crash signatures, not to LinuxGSM start-failure signatures. A "servers running count != expected" heartbeat would have caught this within minutes.

**Fix:** Permanent `chmod +x "$target"` after every successful swap in `ktp-scheduled-restart.sh`. Idempotent. Deployed in-place on all 5 hosts ~09:00. Backup saved as `.chmod-patch-bak-20260424`. Canonical source committed as `14e7612`.

**Recovery confirmed:**
- All 24 active instances running
- CPU pinning correct (applied by `ktp-chrt.timer`'s 5-min reconciliation)
- All binaries showing SCHED_FIFO priority 50
- Startup logs show `KTPMatchHandler version=0.10.114` (probe deployed)
- Plugins loading cleanly with **no `[performance issue]` warnings** — confirming JIT activation worked (Debugger hook absent = JIT active)
- Engine banner shows `Version: 3.22.0.917-dev+m` due to pre-existing `appversion.h` auto-version drift (git commit count ≠ CHANGELOG version) — binary is 920, cosmetic mismatch only

### Apr 24: KTP-ReHLDS v3.22.0.923 — HLTV `spawn` opcode alert suppression (held on main)

With fleet back up, revisited the long-standing HLTV `spawn` opcode overhead TODO. Telemetry: HLTV SPAWN n=7591 p50=4.818ms, real-client SPAWN n=522 p50=1.812ms — ~2.6× asymmetry, fully localized to `WriteSpawn`'s `gamedll` phase (HLTV p50=3.197ms vs real p50=0.062ms — ~50× asymmetry). Real clients hit a short-circuit inside `dod_i386.so`'s `WriteSpawn` callback while HLTV takes the iterate-all-entities slow path. Game-DLL cost, not KTP-controllable; HLTV legitimately needs all-entity state for demo recording.

Suppress the `[KTP_OPCODE]` alert at the threshold check when `cl->proxy != 0` AND command starts with `"spawn "`. Preserves real-client alerts; kills the noise floor (historically ~85% of all `KTP_OPCODE` alert volume was HLTV spawn). Fine-grained `[KTP_SPAWN]` / `[KTP_WRITESPAWN]` phase profiling continues for both. Committed `a2fc6ce`.

### Apr 24: Fleet Health Heartbeat Alerter (response to outage)

Direct response to the 5h45m undetected outage. `ktp-fleet-health.sh` runs as 1-minute cron on each of the 5 hosts. Checks `pgrep -c hlds_linux` against expected count (5 baremetals, 4 Chicago via per-host `~/.ktp-fleet-health/config.sh` override). Single Discord alert on state transitions — one 🚨 red DEGRADED post when count drops below expected for 3 consecutive minutes (debounce), one ✅ green RECOVERED post when it returns. Silent otherwise.

**Design choices:**
- Posts direct to test webhook channel, not via Cloud Run relay — one fewer dependency in the alert path. If the relay goes down (the scenario we care about most), alerts still fire.
- State in `~/.ktp-fleet-health/state` (per-host). Hysteresis: outages produce exactly one DOWN + one UP alert.
- `set -euo pipefail` + graceful curl-failure handling — alerter can't take down a host even if Discord is unreachable.

Verified end-to-end. Committed `535f005`. **Would have caught today's outage within ~3 min, vs the 5h45m actual window.**

### Apr 24-25: KTPAntiCheat Integration — Phases 1-5 shipped

Full plan + per-phase contracts live in the private KTPAntiCheat repo. Eight phases scoped 2026-04-24, of which phases 1-5 + 8.x shipped within ~36 hours.

Touchpoints visible in this repo's history:
- **KTPMatchHandler 0.10.115** ships the game-server-side integration handshake — match-start and match-end announcement to the AC backend, idempotent on re-fire, gated on `<configsdir>/ac.ini` so the integration is a silent no-op when absent. Internals of what AC does with those signals stay in the private repo.
- **Discord Relay 1.0.1** gained `allowed_mentions` passthrough to support the verdict-embed flow.

Subsequent rollout phases are time- and adoption-gated; detail lives in the private repo (deliberately not documented here — public repo).

### Apr 25: KTPAdminBot Phase 8 — `/ops` Cog

The Discord admin bot's `/ops` command surface (fleet-ops tooling) shipped over five sub-phases on the same day. Implementation lives in the private KTPAdminBot repo.

The one piece visible in this repo's history: a **new metrics aggregator daemon** (KTPProfileAggregator, also private) that paramiko-tails 25 game-server logs every 5 min, parses `[KTP_PROFILE]` and `[KTP_SPIKE_*]` lines, and persists to a new `ktp_telemetry_metrics` + `ktp_telemetry_watermarks` MySQL schema. First cycle clocked at ~4.1s, 24/24 servers ingested cleanly. Distinct from the existing `ktp-server-monitor.py` cron — that polls RCON `stats`; the aggregator handles engine-emitted profiler data.

### Apr 25: JIT Activation A/B Verdict

Post-JIT FPS snapshot pulled after a full matchday of stable post-restart operation. Snapshots at `KTPInfrastructure/monitoring/fps_baselines/fleet_fps_2026-04-23_pre-jit.json` (n=127,543) and `fleet_fps_2026-04-25_post-jit.json` (n=138,069). Pull/diff scripts persisted at `pull_fleet_fps.py` + `diff_fleet_fps.py`.

**Headline results:**
- **ATL:27016 normalization confirmed** — σ 30.70 → **6.90** (4× tighter), min 842.0 → 904.7. The pre-JIT anomaly WAS interpreted Pawn tail latency. Explicit test target.
- **Per-instance σ compression on 22 of 24 instances** (-0.4 to -2.0 typical). Per-host σ down on Dallas, Denver, Chicago.
- **Fleet p50 unchanged** (978.2 → 978.3) — JIT didn't move the median. Median fps was already at the structural Sleep+work cap, not Pawn execution cost.
- **Tail bias improved:** % in NFO window 998-1002 went from 3.17% → 4.34% (+37% relative).
- **cmd_ready 163ms spike rate dropped to zero** in same-day grep (~20h of current logs). Pre-JIT averaged ~1.5 events/day on NY2/NY3.

Two outliers explained as non-JIT events: NY:27015 mostly down (n=861 vs 5561 expected), ATL:27019 had a localized live-match event in hours 18-19 EDT.

**Custom-kernel research does NOT de-escalate** per the runbook gate (post-JIT p50 ≥ 990 / σ ≤ 8 not met). Kernel TODO stays at Medium priority — proceed to Experiment A (preempt=full on ATL baremetal canary) when a maintenance window opens.

### Apr 25: KTPInfrastructure PRs #3, #4, #5 — All Merged

Three PRs from @JimmyLockhart65616 landed Saturday evening:

- **#4** (`0ba7a77`) — `lint-configs` Makefile target rejects builds when `debug` is present in `config/online/plugins.ini`. Future-proofs JIT activation against regressions on plugins.ini edits.
- **#5** (`5598657`) — `make build-data` target wraps the HUD Observer compose build with `DOD_HUD_PATH` validation + optional `NO_CACHE=1`.
- **#3** (`7a758b3`) — local-prod parity: plugin/module load order matches Denver 5/ATL1:27015/NY1:27015, runtime base 22.04→24.04 (matches fleet glibc 2.39), stock-plugin compile pipeline, Makefile QoL. Required Makefile rebase against current main after #4 + #5 landed (single conflict on local-development `.PHONY` line; combined `build-data` + `refresh`/`refresh-local` cleanly).

### Apr 25: KTPAdminBot 0.8.0/0.8.1 — Multi-Guild Routing

Single Discord application token now serves multiple guilds with per-guild command-set filtering. Primary guild: full `/ac` + `/ops`; secondary guild: `/ops` only. Discord allows the same bot user across multiple guilds simultaneously — one process / one gateway / one token.

`Config.guild_id` / `admin_role_id` scalars replaced by `tuple[GuildConfig, ...]`. Helpers `role_for_guild(gid)` / `mode_for_guild(gid)` / `primary_guild`. `bot.py setup_hook` iterates guilds, uses `tree.copy_global_to(guild)` + (for ops-only guilds) `tree.remove_command("ac", guild=...)` before per-guild `tree.sync()`. Internal verdict-embed HTTP listener starts only when a full-mode guild is configured. `interaction_check` in cogs routes role lookup through `cfg.role_for_guild(interaction.guild_id)`. Legacy `GUILD_ID` / `ADMIN_ROLE_ID` accepted as back-compat aliases.

0.8.1 fixed a dataclass field-ordering crash from `default_factory=tuple` on a non-defaulted-fields-after dataclass. Deployed to a second guild (579024206931689482) for league-side fleet ops without exposing AC admin tooling.

### Apr 25: KTPAntiCheat README Rewrite

README was last meaningfully updated for v0.3.1 — since then 8 integration phases shipped (Gaps 1-4, Phases 5/8.2/8.3/8.4) all in the API (now 0.3.10) and KTPAdminBot. README still told admins to curl 4 endpoints and didn't mention the bot. Net change: +135 / -33. Committed `a0e135e`.
- Restructured for the bot-first admin workflow; per-section detail lives in
  the private repo's README (deliberately not enumerated here — public repo).

### Apr 25: ktp_version_reporter Shared Include + 9-Plugin Onboarding

First concrete deliverable for the test infrastructure plan + Tier 2 prerequisite (per-plugin live-version reporter that integration tests can assert against).

**`KTPAMXX/plugins/include/ktp_version_reporter.inc`** (391e5389): provides `KTP_RegisterVersion(name, version)` for plugins to call from `plugin_init()`. The first-loaded plugin registers the `amx_ktp_versions` rcon command (ADMIN_RCON); subsequent plugins append their info to a shared localinfo registry. When invoked, prints fixed-width table: name | version | git SHA | build time (UTC). Build-time SHA + UTC timestamp injected via temp `build_info.inc` written by each plugin's compile.sh from `git rev-parse --short HEAD` + `date -u`. Include uses `#tryinclude` with "unknown" fallback for off-toolchain compiles.

**Onboarding side-effect: discovered + fixed compile.sh `cp -r` nesting bug.** `cp -r src dst` semantics — when `dst` already exists, source contents get copied INTO it as `dst/src/...`. First-run worked; re-runs accumulated `/tmp/ktpbuild/include/include/...` layers. Pre-existing files survived from the first-ever run; new shared includes added later landed at the nested path and were invisible to amxxpc. Fixed via `rm -rf "$TEMP_BUILD"` before `mkdir`. Affected scripts: 4 patched (3 already had `rm -rf`, 2 used `mktemp -d` so unaffected).

**Adopters:** all 9 plugins onboarded in one evening. Three plugins also had non-standard version constants standardized to `PLUGIN_NAME` / `PLUGIN_VERSION` / `PLUGIN_AUTHOR` for fleet-wide convention consistency.

| Plugin | Old version | New version | Constants standardized |
|---|---|---|---|
| KTPMatchHandler | 0.10.115 | **0.10.116** | (already standard) |
| KTPHLTVRecorder | 1.5.6 | **1.5.7** | (already standard) |
| KTPCvarChecker | 7.22 | **7.23** | `gs_PLUGIN`/`gs_VERSION`/`gs_AUTHOR` → `PLUGIN_NAME`/`PLUGIN_VERSION`/`PLUGIN_AUTHOR` |
| KTPFileChecker | 2.6 | **2.7** | `gs_PLUGIN`/`gs_VERSION`/`gs_AUTHOR` → `PLUGIN_NAME`/`PLUGIN_VERSION`/`PLUGIN_AUTHOR` |
| KTPAdminAudit | 2.7.12 | **2.7.13** | `PLUGIN`/`VERSION`/`AUTHOR` → `PLUGIN_NAME`/`PLUGIN_VERSION`/`PLUGIN_AUTHOR` |
| KTPGrenadeDamage | 1.0.4 | **1.0.5** | (already standard) |
| KTPGrenadeLoadout | 1.0.7 | **1.0.8** | (already standard) |
| KTPPracticeMode | 1.4.1 | **1.4.2** | (already standard) |
| KTPScoreTracker | 1.1.0 | **1.1.1** | (already standard) |

All 9 .amxx files compile clean and are locally staged. Production deploy held to **Monday 2026-04-27** (post-playoffs) per "no fleet changes during matchday" discipline.

### Apr 25: Operational Infrastructure

| Item | Detail |
|---|---|
| **Fleet Drift Audit** | Weekly cron on data server (`/etc/cron.d/ktp-fleet-audit`, Mon 05:00 ET) SSH-fans-out `fleet-drift-snapshot.sh` to all 5 game hosts and compares against declarative expected-state files in `KTPInfrastructure/provision/`. Five categories: sysctl, binary md5, GRUB cmdline, systemd timers, rc.local. Per-host `sample_port` field lets the audit sidestep canary-occupied ports. Discord alerts state-diff based (transitions only). SSH auth migrated to dedicated ed25519 key — the shared pre-rotation dodserver password is out of audit config entirely. |
| **Data-Server Health Check** | Hourly cron (`/etc/cron.d/ktp-data-server-health`) checks `mysql`, `nginx`, `hlstatsx`, `hltv-api`, `ktp-ac-api`, `ktp-file-distributor`, `hltv-restart.timer`, plus HLTV instance count (expected 24). State transitions only. |
| **HLTV Demo Retention** | `/usr/local/bin/ktp-demo-retention.sh`. Tiered: `draft/` 180 days, `12man/` + `scrim/` 30 days; `ktp/` (official matches) is kept permanently. Both changed by operator ruling 2026-11-10 (previously `ktp/` 180 days, `12man/` + `scrim/` 90 days). Daily delete cron 04:30 ET; weekly preview alert Sunday 09:00 ET listing upcoming deletions to both KTP + 1.3 Discord channels. |
| **KTPAMXX CI Replaced** | Master CI had been red since 2026-04-16 — `support/checkout-deps.sh` cloned stock `alliedmodders/hlsdk` but `meta_api.cpp` references `pfnClientCvarChanged` which exists only in `afraznein/KTPHLSDK` fork. Replaced with KTP-native workflow on `ubuntu-22.04` (glibc 2.35 floor for backward-compat), single-compiler `gcc-9-multilib`, explicit KTPHLSDK + metamod-hl1 + ambuild checkouts. Windows MSVC dropped (no Windows build); clang-11 dropped (incompatible with `-m32 -flto` on 22.04). |
| **cadaver collaborator access** | New `cadaver:hud` account with NOPASSWD sudo provisioned across all 6 KTP hosts. Enables external collaborator deploys of `KTPHudObserver.amxx` companion plugin. |

### Apr 25: Investigations Closed

**Denver microcode — not actionable.** Denver's ~1.5× steam-phase spike magnitude vs Atlanta was hypothesized to stem from stale CPU microcode (`0x21` Denver vs `0x28` Atlanta). Tested 2026-04-22 by full reboot after confirming `intel-microcode` was already at latest Ubuntu version: microcode remained `0x21`. Ubuntu's package does not contain a newer blob for Intel Xeon E3-1240v2 (Ivy Bridge). Hardware-generation-inherent (Ivy Bridge vs Haswell), not fixable via standard channels.

**`ktp-scheduled-restart.sh` race condition — fixed.** First-instance (`27015`) startup was racing its own STOP phase's async tmux kill-session teardown with the subsequent START, producing "NOT SET is already running" aborts. Polling loop after `./dodserver stop` waits for both `hlds_linux` processes and all `dodserver` tmux sessions to terminate (max 30s) before firing the next `start`. Also consolidated: Chicago's previously-custom restart script (port 27019 exclusion) replaced by the generic one + per-instance `.ktp-disabled` marker mechanism.

---

## New Components — April 2026

Four new components joined the stack this month, forming a separate admin/ops tier alongside the game stack. The first three (KTPAntiCheat, KTPAdminBot, KTPProfileAggregator) are **private repos** — what follows is a high-level acknowledgement; design and implementation specifics live in their respective in-repo documentation. The fourth (KTPCrashReporter) ships in-tree under this repo's `monitoring/crashreporter/`.

A friendly-alias convention (`ATL1...CHI5`) was formalized this month across the admin tier — already in use in `match_id` formatting, adopted as the canonical embed key for KTPCrashReporter, and migrating into KTPAdminBot's `/ops` cog. See `TECHNICAL_GUIDE.md` § Admin Infrastructure for the mapping.

### KTPAntiCheat

League anti-cheat for competitive Day of Defeat. **100% VAC-safe**, runs as a desktop client on Windows + macOS (Avalonia UI) with a server-side ASP.NET Core API on the data server. The API exposes integration endpoints used by KTPMatchHandler (match announce/end, session upload metadata) and admin endpoints used by KTPAdminBot. Methodology and detection mechanisms live in the private KTPAntiCheat repo.

### KTPAdminBot

Discord admin/ops bot. Python / discord.py 2.x. Runs on the data server as a systemd service. Surfaces `/ac` (anti-cheat admin) and `/ops` (fleet operations) slash-command groups, gated on a configurable admin role. Multi-guild routing (0.8.0+) lets one bot user serve multiple guilds with per-guild command-set filtering. Implementation specifics are in the private KTPAdminBot repo.

### KTPProfileAggregator

Metrics aggregator daemon on the data server that paramiko-tails fleet console logs every 5 min, parses engine-emitted profiler data, and persists to MySQL for downstream querying. Implementation lives in its private repo. Distinct from the existing `ktp-server-monitor.py` cron (which polls RCON `stats` per minute) — different data source, different cadence.

### KTPCrashReporter

Per-host inotify watcher + `gdb` wrapper that turns kernel-emitted core dumps into Discord embeds in `#ktp-crashes`. Lives in this repo at `monitoring/crashreporter/` (no separate repo — it's a thin gdb wrapper with no IP worth siloing). Runs as `ktp-crashreporter.service` on every game host, fleet-deployed 2026-04-22 in conjunction with the fleet-wide `kernel.core_pattern` change. Adopts the friendly-alias convention formalized this month — embeds lead with `ATLn`/`NYn`/`CHIn` headers so operators can grep crash history alongside `match_id`. Sidecar `.bt` and `.reported` files persist next to each core for human triage; the core itself is never deleted, so any `gdb` session can be reopened later. See `TECHNICAL_GUIDE.md` § Admin Infrastructure → KTPCrashReporter for install + operate detail.

---

## May 2026 - HLTV Rebuild, 1000fps, Shutdown Races

**Focus: stabilizing the always-on HLTV recording architecture, closing the April HPAK crash chain, reaching true 1000fps at idle CPU cost, and the start of the KTPAmxxCurl shutdown-race saga — a crash class whose real root cause wouldn't be found until July.**

The Spring 2026 season ended 2026-05-03, so the second half of the month ran on organic traffic rather than match load. That made it a good window for infrastructure work: the Tier-2 integration-test runner went live, the score-persistence subsystem was built and canary-validated, and all fleet credentials were rotated.

### May 1-4: HLTV F+A Architecture Shakeout

The always-on recording architecture (KTPHLTVRecorder 1.7.0 + the demo-renamer service, deployed April 29) needed a shakeout week:

| Date | Fix |
|------|-----|
| 05-01 | Renamer "double-friendly" filename bug — `match_id` already ends in the host alias for some match types, so the renamer appended it twice. One-line fix; 12 stuck demos backfilled (KTPInfrastructure 1.5.11) |
| 05-03 | **Data-server disk 100% incident** — always-on recording raised raw `auto_*.dem` churn to ~75 GB/day fleet-wide, and the cleanup script was still tuned for the old architecture (7-day threshold, daily cadence). Manual sweep freed 305 GB; retuned to a 6-hour threshold every 30 minutes |
| 05-04 | Four observability bugs from the first post-matchday soak — all label/monitoring issues, zero actual data loss: h2 demos mislabeled when HLTV's internal file rotation straddles the half boundary, a false-negative `/state` recording check (the journal line it looked for only appears when externally polled), a duplicate-OPEN guard for re-fired match-start forwards, and a soak-verify grep matching its own success line as a failure (1.5.14) |

### May 4-13: The KTPAmxxCurl Shutdown-Race Saga (Chapter One)

Servers started segfaulting at the nightly 03:00 restart — always at shutdown, always inside the curl module's static destructors. This month produced three point releases against it; the full story took until July to land.

- **1.3.9 (05-05):** root-caused the visible crash — the module's singleton destructor runs at process exit *after* KTPAMXX core has been unmapped, and its `IsAmxValid()` check calls through a now-dangling function pointer. Fix: an atomic `g_amxxcurl_detached` flag so late destructors take a safe path. Deployed to all 24 active instances the same morning.
- **1.3.10 (05-05, staged 05-09):** moved the flag store earlier to close a residual window. Initially held back as "defensive only" — then a Dallas shutdown crash at a *different* binary offset proved 1.3.9 hadn't covered every destructor sub-path, and 1.3.10 went out.
- **1.3.11 (05-13):** a different crash class entirely — a `std::system_error` thrown across a C callback boundary when libcurl handed the module a stale file descriptor, aborting the process. Fixed with asio's non-throwing `assign` overload plus a catch-all at the boundary.

What nobody knew yet: the reason the module's own detach guard never armed is that **extension-mode shutdown never calls module detach at all** — that discovery, and the structural fix, came in July. The 1.3.11 stale-fd crash also turned out to be a symptom of a self-inflicted socket-lifecycle bug fixed in 1.3.14 (July).

### May 7: HPAK Crash Chain Closed — `sv_send_logos` Restored

The April 22 crash day's precautionary `sv_send_logos "0"` was lifted fleet-wide after the full phased plan completed: hotfix → ReHLDS 920 defensive hardening → three-instance canary soak (1,279 player connects, 36 organized matches, zero cores) → fleet propagation via live cvar change, no restart needed. Sprays visible again.

### May 9-13: Engine Releases + The 1000fps Result

**ReHLDS .921-.923** (held on main since April) shipped riding the 05-10 nightly: five more HPAK NULL guards, physics-loop micro-hoists, and suppression of the noisy HLTV-spawn opcode alert (historically ~85% of all opcode alert volume, none of it actionable).

**The absgrid breakthrough (05-12/13).** April's Stage C experiment — an absolute-time frame grid targeting ~999fps at baseline CPU — had stalled at ~643fps and been written off pending kernel research. A probe build (.924) falsified the working theory: the main loop was iterating cleanly at 1000Hz; the real blocker was `Host_FilterTime`'s frame gate at `sys_ticrate 1000` rejecting ~31% of frames against the loop's bimodal timing distribution. Setting `sys_ticrate 1500` (lowering the gate threshold) took the canary from 690 to 1000fps within two profiling cycles at **no measurable CPU increase** — roughly 50× more CPU-efficient than the never-sleep `-pingboost 4` mode it replaced.

Rolled fleet-wide 05-13: ~24fps lift (fleet average ~975 → ~999.1), the never-sleep canary retired, and server-config layout standardized onto a shared-inheritance pattern across all five hosts in the same pass. The planned custom-kernel research track was closed as unnecessary. A four-day soak through 05-17 held clean.

### May 6: Ten-TODO Day + Tier-2 Runner Live

A single session closed ten open items, the headline being the **Tier-2 integration-test runner going live** on the data server: a self-hosted CI runner that boots a real `hlds_linux` against a mirror of the fleet's module stack and runs integration tests against it (first real run: 39 green). Also landed: the Tier-3 spike-categorizer telemetry aggregator wired into MySQL with a daily digest cron, and a perf-rollup FPS-floor refinement that cut false WARN alerts.

### May 21: Score Persistence Built (Canary-Validated)

KTPAMXX 2.7.17 added the DODX infrastructure for mid-match disconnect/rejoin score persistence (observed-deaths counter, deaths write-back, scoreboard broadcast), and KTPMatchHandler 0.10.13x carried the plugin half. Validated end-to-end on a single canary instance. In hindsight this subsystem's validation gate carried a subtle flaw that would silently reject nearly all production saves — the June deployment made it live, and July's root-causing made it *work* (see July).

### May 31: Fleet Credential Rotation

An audit found fleet credentials had been exposed in a public repository's history. All fleet SSH, game RCON, and database credentials were rotated the same day, and the exposure class was addressed going forward (public repos use placeholder conventions for hosts and secrets; one-off deploy tooling with embedded credentials is gitignored). A follow-up history audit in June confirmed no evidence of misuse.

---

## June 2026 - Hitreg Audit & LAN Preparation

**Focus: a fleet-wide hit-registration audit that found a years-old lag-compensation misconfiguration, engine telemetry to attribute the remaining frame spikes, and the provisioning dry-run for the July LAN.**

### June 11: The Hitreg Audit — Lag Compensation Root Cause

The long-standing "high-ping players are harder to hit than on legacy servers" complaint finally got a systematic audit, and the answer was a config value based on a wrong premise. The fleet ran `sv_unlagsamples 20` on the theory that at 1000Hz, more samples meant finer smoothing. But the client frame buffer advances per *client packet* (~100/s), not per server frame — so 20 samples meant ~200ms of latency smoothing, and the jitter guard scaled with it such that **a single ping spike silently zeroed lag compensation for subsequent shots**. Exactly the busy-server, high-ping-target pattern the complaints described.

Fix: `sv_unlagsamples 1` (the engine default), set live and persisted on all instances 06-11. **ReHLDS .925** (06-12) added verification telemetry: a counter for how often the live config zeroes compensation, plus a shadow recompute of what the old 20-sample config would have done on the same traffic.

The same audit produced the **CPU placement policy**: on the 4-core/8-thread bare metals, five instances can't all get exclusive physical cores, so the highest-stakes match goes on the one instance with a clean exclusive core, and the two instances sharing a physical core don't host simultaneous matches.

### June 16: Audit Closed on Load Data

A four-day telemetry pull with real match traffic (15,332 spike frames across 24 instances) settled both audit questions:

- **Lag compensation:** the new config zeroed compensation **zero** times; the shadow counter showed the old config would have done it thousands of times on the busiest instances. Root cause confirmed, fix validated.
- **Frame spikes:** severe ≥50ms spikes were 97% physics-phase, attributed by the .925 per-entity telemetry to `dod_control_point_master`'s think function inside the closed-source game DLL — recorded at the time as "inherent to stock DoD, no KTP-side leverage." *This interpretation was overturned in July:* the game thread wasn't burning CPU in that think, it was **blocked on disk I/O** from per-line log writes. The June conclusion was measuring where the thread was, not why it was stuck. (See July — the async log writers.)

**ReHLDS .926** (06-16) split the I/O telemetry by sink (UDP logaddress vs disk file write) — the cheap diagnostic that would later prove which sink was blocking — and retired the now-answered audit instrumentation. Also that day: **KTPAdminAudit 2.7.14** (contributed) removed a synchronous `server_exec()` from the `.changemap` countdown that corrupted the destination map's task scheduler, and the HLTV `/state` endpoint's false "not recording" warnings were fixed (a fixed-delay journal scan replaced with poll-until-fresh).

### June 21: LAN Provisioning Dry-Run

Full scratch-host dry-run of `lan-deploy.sh` on the actual July LAN machine (Ubuntu 26.04): six game servers up, pinned, at ~990fps, with HLStatsX/HLTV/FastDL/MySQL/TeamSpeak alongside. The newer OS surfaced ~16 provisioning fixes (sysctl application at boot, kernel flavor availability, library naming, MySQL auth plugin and schema compatibility, service drift) — all fixed and committed, which is the point of a dry-run a month early.

### June 23-30: Tier-2 Self-Sustaining + Odds and Ends

- **KTPMatchHandler**: new `ktp_half_end` public forward (contributed) — the existing `KTP_HALF_END` log line never reaches `register_logevent` in extension mode, so plugin consumers (KTPHudObserver) needed a real forward.
- **Tier-2 runner** became self-sustaining: nightly scheduled runs (not just PR-triggered), per-run recompiles of companion plugins from upstream master so the runner can't silently drift from live code, a Discord heartbeat so a dead runner reads as dead rather than green, and dynamic version pins instead of hardcoded constants.
- Three quarantined maps (`dod_caen2`, `dod_overlord`, `dod_zalec` — missing-model crash risks) restored fleet-wide after the missing models turned up elsewhere on-box.
- **DODX 2.7.18** staged and activated (06-30): adds a dormant per-shot `dod_client_weapon_fire` forward for future work; no consumer yet.
- The **WSDoD LAN web app** (dodworldseries.com) — captain seeding, schedule, result reporting, live standings, bracket, Discord check-in, demo/VOD uploads, map veto — had been built in a ~57-commit sprint June 1-11; the domain went live with HTTPS 06-15.
- Anti-cheat client and API releases continued in the private repo.

---

## July 2026 - Root-Cause Month

**Focus: the month the long-tail mysteries fell. The frame-spike class, the shutdown segfault class, the score-persistence rejections, and the stale-name class all got root-caused and fixed. Most traced back to one structural fact about extension mode. All of it ran on a release train against the 2026-07-24 LAN freeze.**

### The Extension-Mode Lifecycle Reckoning

The unifying discovery of the month: **large parts of stock AMX Mod X's init and teardown only exist on the Metamod code path, and KTP doesn't run Metamod.** State that Metamod-era code reset per map was never reset; teardown Metamod performed at shutdown never happened; forwards Metamod-era wrappers fired never fired. Four separate production incidents traced back to this one fact:

| Incident | Root cause | Fix |
|----------|-----------|-----|
| Recurring shutdown segfault (Chicago, later matched to a Dallas core) | Extension-mode shutdown never calls module detach — module static destructors ran after KTPAMXX was unmapped | ReHLDS .928 `KTP_ExtensionShutdown` callback + KTPAMXX 2.7.22 export; module detach now runs at every shutdown. Positively verified: the detach log lines appear on every nightly stop, and the crash class has not recurred |
| Score-persistence saves silently rejected | DODX's observed-deaths counter was reset only in a Metamod-only code path — it grew forever, and the validation gate compared it against live values | Reset wired into extension-mode paths (2.7.20), counter made structurally exactly-once (2.7.22), gate re-tuned (0.10.144) |
| Mid-match crash on a Dallas instance | The `hostname` cvar pointer is cached in Metamod's spawn hook — never in extension mode; NULL for the process lifetime | 2.7.22 caches it in extension-mode init + NULL guards |
| Stale player names everywhere (`get_user_name` returned connect-time names for the whole session) | The engine's `SV_ClientUserInfoChanged` hookchain call site had been disabled since Dec 2025 — the `client_infochanged` forward never fired in extension mode | ReHLDS .929 re-enables it behind `ktp_userinfo_hook` (exactly-once dispatch, live rollback cvar); KTPAMXX 2.7.24 fixes the forward's ordering so rename detection works |

### The Frame-Spike Class: Solved and Killed

June's "no leverage — it's the game DLL" conclusion was overturned on 07-03 by off-CPU profiling on a live New York instance: the game thread wasn't burning CPU inside entity thinks, it was **blocked on ext4 journal commits** — synchronous per-line log writes (open/write/close per line, on the game thread) stalling up to 167ms on the consumer SSDs. Seventeen of seventeen stall timestamps matched AMXX log lines. One offender was a debug log in KTPPracticeMode that fired on every grenade explosion in every live match (removed in 1.4.3).

The fix was structural, in both layers that write logs:

- **ReHLDS .927 (async log-file writer):** the game thread enqueues lines into a ring buffer; a writer thread owns the file. Full queue drops-and-counts, never blocks. `ktp_log_async 0` is an exact-legacy-path rollback. Canaried on New York through a prime-time match night (game-thread worst-case fell from 167ms to ≤1ms while the writer absorbed 72-187 disk stalls per instance), then fleet-wide at the 07-04 nightly.
- **KTPAMXX 2.7.19 (async CLog):** the same treatment for `log_amx`/`LogError`, plus per-map log rotation that extension mode had never run.

The proof arrived in the telemetry: all five physics-phase stall-magnitude classes — 12,282 lifetime occurrences in the worst bucket — **stopped firing entirely** the night the async writers activated, and stayed at zero.

### Score Persistence: From Silently Broken to Declared Live

The May-built subsystem turned out to have been rejecting nearly every save in production — the validation gate demanded two independently-derived death counts agree exactly, and they legitimately differ by one in a common case. The July arc: root cause (the never-reset counter, 07-05) → lifecycle fixes (2.7.20/2.7.22) → plugin-side baselines and resync (0.10.142/0.10.143) → gate re-tuned to tolerate exactly the benign divergence while still refusing anything shaped like real corruption (0.10.144) → **declared live 2026-07-13** on a validation sweep: 36 validated saves, zero rejections, six disconnect-rejoin cycles restored exactly.

One methodology lesson from the arc stuck: single-instance sweeps flatter the result. The rejection rate measured on one host read 4.5% when the true fleet rate was ~14%. Multi-instance data before declaring anything live.

### Full-Stack Review Fix Waves (07-05 → 07-18)

A five-agent full-stack code review (07-05) plus deeper per-surface assessments drove a coordinated fix-and-deploy sequence, shipped as attribution-clean waves — one change class per nightly, never an engine cut and a plugin wave on the same night:

| Wave | Contents |
|------|----------|
| 07-07 | KTPAMXX 2.7.20 + KTPMatchHandler 0.10.142 (two long-standing criticals: OT state clobber, permanent changelevel-debounce latch) — activated early via a manual restart-script run |
| 07-07 | Discord Relay 1.1.0 deployed: Node 22, dead code and unauthenticated debug endpoints removed, timing-safe auth |
| 07-09 | ReHLDS .928: every-attempt RCON audit, `KTP_ExtensionShutdown`, `ktp_extension_loaded` sentinel, async-writer hardening |
| 07-10 | Wave A/B plugins: KTPMatchHandler 0.10.143, KTPScoreTracker 1.1.3, KTPAdminAudit 2.7.17 (timed-ban persistence + `.unban` + failed-RCON consumer), KTPCvarChecker 7.29 (silent-client tripwire), KTPPracticeMode 1.4.6, KTPHLTVRecorder 1.7.1, KTPGrenadeLoadout 1.0.9, re-keyed KTPFileChecker |
| 07-11 | Platform wave: KTPAMXX 2.7.22 + ReAPI 5.29.0.365. Refcounted SP forwards closed a multi-year mystery — recycled forward handles executing the wrong callback explained both a historic event double-fire and a silent timer-loss class. Plus the `hostname` NULL fix, shipped one day after the crash it fixes was captured live |
| 07-12 | KTPCvarChecker 7.30 (`cl_mousegrab` de-enforced for windowed/multi-monitor players) |
| 07-14 | KTPAmxxCurl 1.3.14: the socket-lifecycle fix — the module had been closing sockets libcurl still owned, destroying connection reuse for every HTTP call on the box. Post-activation: zero warnings, zero cores |
| 07-15 | KTPMatchHandler 0.10.145 (contributed `.override_ready_limits` for HUD-clock validation) + KTPHLTVRecorder 1.7.2 |
| 07-17 | KTPMatchHandler 0.10.146: all ~10 match-teardown exits routed through one idempotent notifier — every exit now closes every sink (Discord, HLStatsX, backend match row) |
| 07-18 | KTPAMXX 2.7.24: the extension-mode lifecycle cut (changelevel-failure recovery, disconnect cleanup, `client_infochanged` ordering, message-parameter bounds) |
| 07-19 | ReHLDS .929: `SV_ClientUserInfoChanged` re-enabled behind `ktp_userinfo_hook`; live rename test passed (exactly one dispatch, fresh name, no kick) |

### Monitoring & Operations Rework

- **Netdata retired fleet-wide (07-02)** after its plugin collection was found consuming significant CPU on a housekeeping core that hardware-shares with a game instance. Replaced by the in-house script set (fleet-health heartbeat, perf rollup, crash reporter, telemetry aggregation — see TECHNICAL_GUIDE § Fleet Monitoring).
- **Host tuning additions (07-02):** transparent hugepages forced to `never`, soft-lockup watchdog disabled on isolated cores; both persisted across reboots. Firmware interrupt rates measured and ruled out as a hitreg factor on all bare metals.
- **`mp_logecho 0` fleet-wide (07-09):** AMXX event lines no longer echo to console; log analysis reads AMXX logs directly.
- **The core-dump location trap (07-14):** every prior wave's "no new cores" check had been searching the game trees, where the only `core.*` matches are innocent files (`core.so`, `core.ini`, `core.wav`) — a check that looks clean whether or not anything crashed. Cores actually land in the system temp directory. A full historical sweep confirmed the bad check had never actually masked a crash (an independent crash-reporter alert path existed the whole time), and the correct check is now codified. The same sweep matched a June Dallas core to the Chicago shutdown-segfault signature — independent confirmation that the class was structural, not host-specific.
- **Perf-rollup gates hardened (07-14):** the async-log fix worked so well that most hosts' spike baselines collapsed to zero, which would have made the statistical alert gate fire on a single 10ms frame. Added magnitude floors, a severe-stall bypass, and an absolute ceiling so a slowly-degrading host can't hide inside its own worsening baseline.
- **Fleet topology:** Chicago's fifth instance — disabled since April because 4 dedicated vCPUs can't host 5 instances without contention — was deleted outright 07-13. The fleet is now a flat **24 instances** (4×5 bare-metal + 4 Chicago), with the 4-instance Chicago configuration measuring best-in-fleet on every spike metric.
- **Backend deploys (07-19):** Discord Relay 1.1.1 (idempotent-only 5xx retry, per-fetch timeouts, surrogate-safe truncation), KTPFileDistributor 1.1.3 (rename emits delete for the old path; per-server key failures isolated), HLTV restart script verifies each instance alive post-restart before reporting green.
- **Process lesson (07-09, preserved on purpose):** an evening investigation concluded fleet RCON authentication was broken; a same-evening re-investigation found both "failures" were bugs in the ad-hoc probe tool (an unstripped trailing newline; a CRLF-vs-LF config read). The engine had been fine throughout. Standing rule since: RCON tooling reuses the canonical tested client, nobody hand-rolls the wire protocol twice.

### Tier-2: The Runner That Must Match the Fleet

Two coverage findings this month sharpened what the integration-test tier is for:

- **Stack drift (07-10):** the runner's module stack had silently drifted from the fleet — recent green runs had been certifying an environment production didn't run. Re-synced, and a drift tripwire added to the 6-hour heartbeat comparing the runner's binaries against a fleet reference host. Policy: the runner is re-synced deliberately after each verified fleet wave, never automatically.
- **The keep-alive blind spot (07-13/14):** the mock HTTP relay spoke HTTP/1.0, so libcurl never cached a connection — meaning Tier-2 had never exercised the curl module's connection-reuse path, where its entire crash history lived. The mock now defaults to keep-alive and counts TCP connections separately from requests; the new reuse test was verified **red on the old build before its green was trusted** on the new one. A regression test nobody has watched fail is a test nobody should trust.

### Anti-Cheat (High Level)

KTPAntiCheat client and API releases continued through the 0.7.x line in the private repo: the client remains mandatory for league play and version-gated (the backend advertises the required version; the client self-updates), the API moved behind TLS, and match-linkage integration on the game-server side was hardened (0.10.146's teardown coverage closes every match row). Detection specifics stay out of public docs by policy.

### Rounding Out: The Pre-LAN Calendar

The month closed with the release train through the 2026-07-24 LAN freeze: KTPAmxxCurl 1.3.15 (crash-safety hardening at every game-thread boundary) built 07-18 and staged for the 07-20 nightly, the Tier-2 runner re-synced to the .929 stack, a stale FileDistributor target for the deleted Chicago instance pruned, and a documentation-refresh pass across the C++ repos that produced a standing module/engine release checklist (the short version: commit before you build, verify by checksum not banner, re-verify install paths against a live host, and never skip the docs step again).

---

## August 2026 - Checks That Lie

*This section covers through 2026-08-16. The rest of the month is in the next section.*

**Focus: the month of verification defects — mechanisms that reported success while doing nothing, and checks whose clean result meant nothing. The engine's auto-bans had printed `Banned...` for months without banning anyone; four per-phase spike counters turned out to be four copies of one number; a module confidently self-reported a version seven releases stale; a database dump wrote "Dump completed" after silently skipping tables it lacked privileges for. Each got the same treatment: fix the mechanism, then fix the check so the class can't hide again — a presence check became an equality check, a version string became a checksum, a "completed" banner became a table count.**

The LAN the July freeze protected came and went on the provisioned hardware; the one open item it left — intermittent client-side freezes at the venue — was investigated and excluded from every layer of the KTP stack.

### ReHLDS .930 (fleet 08-08): The Engine's Dead Protections Re-armed

The KTP policy block on the `addip` console command turned out to have disarmed ReHLDS's *own* protections — rcon brute-force banning, the command-flood limiters, the decompression punish all reached the filter list by shelling out to the blocked command. Console and log said `Banned...`; no filter entry was ever added; the offender reconnected instantly. This had been true for roughly seven months on every public instance. The fix splits policy from mechanism (protections call an internal entry point; console `addip`/`removeip` stay refused) and gives every auto-ban a `[KTP_AUTOBAN]` log line — a mechanism that can permanently ban an IP should not be silent. The same cut fixed the launcher segfaulting on every signalled stop, which made it the rare wave shipping two artifacts (`engine_i486.so` *and* `hlds_linux`).

### KTPAMXX 2.7.25 → 2.7.28: The Parity Batch and the Split-Artifact Lesson

- **2.7.25 (08-08)** closed a review batch of extension-mode parity gaps in one cut: `client_connect`/`client_authorized` firing twice per player per map change, `cmdaccess.ini` never loaded, `g_players_num` never decrementing, seized slots reporting the wrong SteamID to disconnect handlers, unguarded DODX message sends that could kill the server, and Metamod-mode passthroughs missing from five ReHLDS hooks.
- **2.7.26 (dodx wave 08-10)** reworked the DODX BSP control-point parser: every `dod_control_point` returned rather than only the indexed ones, origin matches consumed one-to-one, out-of-range owners clamped *and logged*, and an unreadable BSP reported as an I/O failure instead of "bad map data".
- **2.7.27 (core wave 08-11)** added per-usercmd aim and ground-contact sampling with read natives. The cut was NOT-APPROVED on first review and went through five review passes before approval — two of the passes caught regressions the previous pass introduced. The standing policy held throughout: this public layer records **geometry only**; a calibrated threshold that had crept into a comment was removed, because anything that judges the numbers belongs server-side in the private backend.
- **2.7.28 (dodx)** carries the match-scoped weapon-fire batching consumed by KTPMatchHandler's telemetry uploads.

The organizational lesson outlived any single cut: the core and the DODX module build from one repo but **ship separately and can legitimately run different versions** — and every internal document that tracked "the KTPAMXX version" as one number was wrong the moment the halves diverged. A build cut against the stale half nearly shipped before the discrepancy was caught by reading the version off the live binary. Documentation now names the artifact, never the repo, when stating a version.

### KTPMatchHandler 0.10.147 → 0.10.161

- **The OT correctness cluster (0.10.151-0.10.154):** three coupled bugs reachable in *every* multi-round overtime, fixed together because fixing any one alone shifted the failure into the others — and the first fix attempt introduced a regression that review caught (the cut was NOT-APPROVED and re-worked).
- **Abandoned-match leak closure (0.10.152/0.10.155/0.10.157):** an abandoned pending match left in-memory half state and the engine-persistent `ktp_match_competitive` cvar behind, so a later half could run with an empty match id — the exact malformed shape the stats parser had been choking on. The empty-match-id refusal now covers the path that actually leaks.
- **Match-telemetry uploads (0.10.156-0.10.160):** the aim-geometry and weapon-fire batches gained their upload path, with identity carried by roster index rather than reusable slot number, rotation-fair counted truncation under load, and a hard rule that a shot outside a match never borrows a match id. 0.10.158 also stopped the game server emitting every `weaponstats` log line twice — duplicate rows had been flowing into accuracy stats undetected.
- **OT halves went from a hardcoded 5 minutes to `ktp_ot_timelimit`, default 10 (0.10.161)** — ruleset §1.10, decided by season ballot. Read live each OT round; set at server-config level only, because the round announce renders before the per-map config executes.
- **Testability (0.10.148/0.10.150):** `.setstate` was made reachable from the Tier-2 harness — chat-only commands are otherwise untestable, since DoD ships no bot capability.

### The August Plugin Wave (fleet 08-11)

One nightly carried the accumulated plugin releases, verified by checksum across all 24 instances the following morning: **KTPAdminAudit 2.7.20** (the central ban list — see TECHNICAL_GUIDE for the `banned.cfg`-ownership reasoning, the applied-entries-only unban rule, and the truncated-list refusal), **KTPCvarChecker 7.32** (standard tier derived from the full set minus the priority set, retiring a second hand-typed list nothing kept in sync), **KTPFileChecker 2.9** (Discord embed no longer undercounts past the batch buffer), **KTPPracticeMode 1.4.8** (`.grenade` checks the DODX returns before claiming success), **KTPGrenadeLoadout 1.0.11** (enum constants over hand-copied literals), and **KTPScoreTracker 1.1.5** (plus 1.1.4's fix for warmup captures being logged under the previous half's match id).

### Stats Pipeline: HLStatsX 0.3.4/0.3.5 and the Receive-Buffer Lesson

Two releases and two integration-branch fixes landed on the daemon: the accumulator flush became time-gated (it had been running on nearly every housekeeping pass), an event naming an unregistered action now logs instead of vanishing, the log-line property parser stopped swallowing the field after an empty quoted value (the greedy-regex defect that had seeded malformed match ids into downstream tables), and the daemon's UDP receive buffer was actually *requested* at the size the host had long been configured to grant. That last one is the month's theme in miniature: the kernel ceiling (`rmem_max`) had been raised weeks earlier and looked like a fix, but a ceiling is not a request — the socket got its small ask, and nothing changed until the daemon's own `setsockopt` was raised. The granted size is now logged at startup so the gap is visible.

### CI: `preprod` Integration Branches and Lane B

The repos where contributors land work each gained a permanent `preprod` branch as the integration gate: contributors PR into `preprod`, and a separate promotion PR moves `preprod` → `main` after the same automated checks pass. The hard gate is a **deterministic corpus replay** — committed production log corpora driven through an ephemeral MySQL and compared exactly against expected output — which starts no game server and runs no bots. Alongside it, "Lane B" runs a live bot-backed test match end-to-end on ephemeral GitHub-hosted runners only; it is informational by design and deliberately *not* an upgrade path for the Tier-2 suite, whose value is byte-parity with the production fleet. A late-July coverage lesson applied here too: one Lane B job installed a dependency subset and died at test collection while its check stayed green — the fix, as always, was checking that the job *ran*, not that the check passed.

### Credential Hygiene: The Rotation Arc Closed

The last shared secrets still traceable to the 2026-05 repository-history exposure were rotated in early August: the HLTV admin password moved to a fresh value across every proxy config, and the HLTV control API key was split into its own secret rather than reusing the same string. The rotation was staged to survive the fleet's restart cadence (a dual-key acceptance window on the API side, closed once every consumer had cycled), and the config generator was fixed to refuse to invent a default password for new instances rather than silently seeding a weak one — the generator's weak default was invisible precisely because it only fired when a proxy was *added*.

### Anti-Cheat (High Level)

Client and API releases continued through the 0.7.x line in the private repo. On the public side of the boundary, the game layer gained the two integration surfaces described above: the central ban applier (KTPAdminAudit 2.7.20) and the match-telemetry upload path (KTPMatchHandler 0.10.156+, DODX 2.7.27/2.7.28) — geometry reported by the public layer, judgment private, per standing policy.

### ReHLDS .931 (fleet 08-16)

ReHLDS **.931** (cut 08-14, staged fleet-wide 08-15, activated at the 2026-08-16 nightly and verified by checksum on all 24 instances) makes per-phase spike attribution real: the four per-phase spike detail lines had been emitted unconditionally on every spike, so the aggregated per-phase counters were four copies of the spike count and could attribute nothing — measured degenerate across the entire post-.930 corpus before the fix. Each line is now gated on its phase owning a material share of the frame, the counters change meaning at the boundary (documented as such), and the release check that missed the degeneracy was upgraded from a presence census to an equality check. The cut also closed three cross-thread hazards dating to the .913 Steam-thread work and wired up a documented-but-never-implemented rcon-shutdown block.

---

## Late August 2026 - The Capture Contract and the ABI Wave

*Covers 2026-08-16 through 08-31.*

**Focus: two pieces of groundwork for Season 10. The stats pipeline stopped trusting a row count: the capture producer on the game server began announcing what it would send and reporting what it had sent, so the daemon could reconcile the two. And the engine, the scripting core and both hookchain modules were brought onto one declared API version and swapped in a single wave, after it turned out that every consumer had been claiming compatibility with a stock engine whose hookchain table has a different order. Around both, build scripts across the repos were taught to fail when the build failed.**

### KTP-ReHLDS and KTPhlsdk: build and CI gates (2026-08-14 to 2026-08-25)

A run of small changes closed ways a bad artifact could pass as a good one. Upstream's `build.sh` ends in an unconditional `exit 0`, so a failed compile printed the success banner and left the previous `engine_i486.so` in the staging tree, where it then md5-verified perfectly against itself; the wrapper now gates staging on artifacts newer than the run and prints a failure banner (08-14, 08-19). `*.sh` files were pinned to LF on checkout. Upstream's C/C++ workflow, which needs signing secrets and a branch layout this fork does not have, was gated off (08-17), and KTP's own workflow was extended to the `preprod` branch so a coordinated `rehlds_api.h` change can be diffed against its ReAPI counterpart before either side reaches `main` (08-21).

KTPhlsdk had no CI at all despite being a build input for the engine and KTPAMXX. A header-only repo has nothing to compile, so the new gate builds the consumer: it checks out KTPAMXX and runs its build against the SDK checkout (08-19). A second gate (08-25) checks that `NEW_DLL_FUNCTIONS` in `engine/eiface.h` stays append-only, because a reordered or removed member compiles on both sides and shifts every later function pointer at runtime.

### HLTV proxy: rcon reply fix, serve clock in `status`, and a collect path for `proxy.so` (fleet 2026-09-02)

`Proxy::ExecuteRcon` captured command output one byte into its buffer and then formatted the reply from byte zero, a byte nothing in the program writes. Whether an HLTV rcon reply carried its payload or came back empty depended on leftover stack contents: the production build happened to get a non-zero byte, and a clean rebuild of the same commit returned empty replies every time. The byte was made deterministic without changing the wire format that existing consumers parse. In the same period `status` gained a line reporting the broadcast serve clock and a fractional world time (an outside contribution) so a consumer aligning to the broadcast reads the clock instead of inferring it.

Neither change could reach the proxies until 08-30: the top-level build had compiled `proxy.so` on every run and discarded it, because the maintainer wrapper only collected the engine and launcher. The wrapper now collects it. The rebuilt proxy went live on the HLTV instances on 09-02.

### KTP-ReHLDS: `[KTP_PROFILE] net:` record (merged 2026-08-26)

Every profiling record so far measured CPU time the server spent. None measured whether packets arrived or what state a client was in, which is where the recurring "inconsistent hit registration" reports live. The new per-interval `net:` line surfaces state the engine already kept per client: clients with lag compensation off (`cl_lw`/`cl_lc`), clock-window penalty seconds, sequence drops, packets processed with zero latency, choke and loss peaks, and worst single-packet latency and jitter. Fakeclients and HLTV proxies are excluded from every field. It is gated on `ktp_profile_frame` plus a new sub-toggle `ktp_profile_net` (default 1). Per-client state is a parallel array, so `client_t` and the API layout are untouched.

### KTPAMXX build scripts stopped reporting failed builds as successes (2026-08-19 to 08-21)

Callers pipe `build_linux.sh` through `tail` or `tee`, so the shell reported the pipe's status and a failed build read as exit 0. The script now prints a greppable failure banner from an EXIT guard and ends the success path with a sentinel line, and that banner, not the exit code, is what a build is judged by. The same pass fixed three ways the script could stop with no verdict: `configure.py` had no return-code capture, the AMBuild presence guard was unreachable under `set -e`, and `stats_logging.amxx` was staged with no freshness check although the C++ build (`configure.py --no-plugins`) never compiles it. `plugins/compile.sh` got the same treatment: its exit status had been that of a trailing `rm`, so it returned 0 whether every plugin compiled or none did. A third fix rebuilt the AMBuild virtualenv when activation fails rather than when the `activate` file is absent, after a truncated two-byte `activate` produced an error that named the wrong cause.

### ABI header drift gate for the vendored ReHLDS headers (2026-08-25, widened 2026-10-07)

`public/resdk/engine/rehlds_api.h` is compiled into both shipped artifacts and was in no CI check. A byte diff cannot be used because the copy is a deliberate prefix of the engine's header, so `header-drift.yml` asserts the two properties that hold the ABI together: equal version macros, and hookchain entries that are an exact in-order prefix of the engine's. In October the gate was widened to all three offset-bound surfaces (`IRehldsHookchains`, `RehldsFuncs_t`, `IRehldsApi`) by calling the checker KTP-ReHLDS ships, so the repo that owns the layout owns the test. A tracked `rehlds_api.h.bak` that invited restoring a stale header was deleted, and the pre-push hook gained a CRLF and `bash -n` sweep of every tracked shell script, because a CRLF-materialized script makes `set -e` fail as a command and then runs on unguarded.

### Core fixes fielded 2026-08-31: task-manager re-entry, gameconfig resolution, and corrupted player names

Three core changes shipped in the core build that swapped in on 2026-08-31.

**`CTaskMngr` deferred clear (merged 08-26).** 2.7.25 had turned the task manager's in-frame flag into a depth counter, but the site that runs the deferred `clear()` never tested it, so a nested `startFrame()` destroyed the task vector while an outer frame was still iterating it. That is the use-after-free the deferral existed to prevent. The clear now runs only when the depth returns to zero, the same outermost-frame rule `CForward` and the message hooks already used. `scripts/test_reentry_guards.py` locks all three sites and its self-test reintroduces each historical defect.

**Gameconfig "server" resolution (merged 08-25).** A non-empty `mm_gamedll` localinfo whose DLL could not be proven loaded made the resolver fail with no fallback and cache the failure for the life of the process. A declared library that is not mapped at all is now treated as a stale localinfo and falls through to the normal path; one that is mapped but fails the identity check still fails closed. The same block added a resolver for the split-loader shape the bot-driven CI lane uses, where the core is a ReHLDS extension while Metamod hosts the bots.

**Player names collapsing to cvar values (merged 08-30).** The `SV_ClientUserInfoChanged` hook held the pointer returned by `INFOKEY_VALUE` across the `client_infochanged` forward. That pointer aims into the engine's four-slot rotating static buffer, and every `get_user_info()` a handler makes advances the rotation. The defect had been latent since the 2.7.24 fire-before-refresh ordering and became live when KTPCvarChecker 7.35 grew its handler to four userinfo reads: the cached name was overwritten with another key's value, and player names appeared as `rate` or `cl_lc` values on every surface that reads `get_user_name()`. The engine's own name and the scoreboard were unaffected. The hook now copies the name into a local string before the forwards run, and the ordering is unchanged.

### KTPAMXXCurl 1.3.16 / 1.3.17 (fleet 08-19)

Two cuts made on 08-09 and 08-10 reached the fleet together on 08-19, and the module has not changed since. **1.3.16** closed a remote crash: `curl_easy_getinfo` on a string field passed libcurl's pointer straight to the AMX string writer, and libcurl legitimately returns success with a null pointer for an absent header, so a response with no `Content-Type` could segfault the game thread. The numeric and list branches of the same function wrote an uninitialized local back to Pawn without checking the result code; all four now write back only on success. The same cut fixed `curl_get_response_body` returning the previous transfer's body with the new one appended when an easy handle was reused. **1.3.17** fixed transfers that stalled until their timeout: one field recorded both what libcurl last asked for and which socket waits were pending, and when a write completed first on a read-and-write socket the pending read's completion was discarded. Wait state is now tracked per direction. The fix shipped with a standalone harness that fails on the old code and passes on the new (a 512 KB transfer that timed out after 20 seconds completes in tens of milliseconds), and the harness runs in CI.

A bookkeeping lesson came with it: the changelog had pinned the checksum of a build taken before a same-day refactor, so the binary that actually shipped carried a different checksum under the same version label. The pin was repointed at the live binary on 08-25 after reading it off all 24 instances.

### DODX 2.7.29 → 2.7.32: Four Version Numbers for One Release

The work that followed 2.7.28 was developed on two branches that had diverged from each other, and it took four version numbers to ship it. **2.7.29** (08-15) added per-map resolution of the grenade ammo slot (`dodx_get_grenade_ammo_index`, with `dodx_get_grenade_ammo` returning -1 on failure where it had returned 0) and removed the ammo-offset auto-detector in favour of a measured constant. It was built from a branch that lacked the shot-geometry native the live match plugin calls unconditionally, so it would have been a plugin load failure on every instance, and it was retired unshipped. **2.7.30** was cut from the other branch alone and turned out to contain no module change at all, a new checksum carrying nothing. **2.7.31** (08-16) merged the two. **2.7.32** (fleet 08-26) was a further re-cut, because `main` meanwhile carried a fix neither branch had: the Linux control-point private-data struct was one integer short, so every control-point field from the owner down had been returning its neighbour. Windows was unaffected, which is why it only ever showed in production.

Each renumbering was deliberate. A version number that names two differently-based binaries is the trap, and a checksum pinned to a review does not survive a change of base. The rule that came out of it: a different base is a re-cut with a new number and a new review, never a rebuild under the old one.

2.7.32 also added the territorial scoring clock natives (`dodx_get_score_tick_time`, `dodx_get_score_tick_period`), contributed for the broadcast overlay: the control point master's next-award time is the one piece of live match state the DoD client displays nowhere.

A CI gate in KTPAMXX (`support/check_versions.py`) now fails when `product.version`, the README literals and the CHANGELOG disagree. `product.version` feeds five build consumers and the README was hand-copied, which is why only the README had drifted.

### The ReHLDS API Version Gate and the Coordinated Wave (fleet 08-26)

KTP-ReHLDS's hookchain interface had long since diverged from upstream's, with one KTP chain inserted mid-table and more appended, while every consumer still declared an API minor version that claimed compatibility with stock ReHLDS. Hookchain accessors are called by vtable slot fixed at compile time, so a mismatched engine and module do not fail to load; they call the wrong virtual. On 08-19 the engine, the KTPAMXX core, **KTP-ReAPI (5.29.0.368)** and DODX all moved to the same minor version, the core gained a fatal log line where a failed check had previously skipped every extension hook in silence, and DODX gained its own check instead of relying on the core's.

The guard only fires when the engine is older than the module expects, which fixed the activation order: modules first, and all four pieces at one restart. They swapped together at the 2026-08-26 restart, engine build `3.22.0.969-dev` with the core, ReAPI, DODX and the dependent plugins, in the largest single wave the fleet had taken. The engine's change was the version number only: no virtual was added, removed or reordered. ReAPI's cut also carried **5.29.0.367** (08-09), which made the extension-mode unload path delete per-entity callbacks. Those had survived a map change holding raw entity pointers, because the Metamod teardown that cleared them never runs in extension mode. No fleet plugin used the affected natives, so the defect was latent.

ReAPI's reported version string, wrong for seven releases, was corrected in the same cut. It remains a hand-typed literal, so the module is still identified by checksum.

### KTP-ReAPI Build and CI Repairs

A sweep of the ReAPI build in mid-August found the Windows build had been broken since extension mode landed in December 2025: the MSVC project never listed the new source file, and nothing built Windows, so nothing noticed. A Windows compile gate was added to CI, upstream's release workflow (which needs signing secrets the fork does not have) was made inert on the fork, and the build scripts gained a failure banner on every exit path. A header-drift check now compares the module's copy of the engine API header against KTP-ReHLDS at a resolved ref. None of this changed the shipped module. Two follow-ups in early October fixed version-header generation: the CMake target had no declared output and re-ran on every build, and the upstream script split a checkout path containing a space, wrote no header and still exited 0.

### DODX: Control-Point Identity From the Game DLL (merged 08-25, fleet 09-04)

DODX's control-point array has to be in the same order the game DLL uses in its capture messages, or a capture is credited to the wrong flag. Extension mode misses the message that carries that order, so it had been inferred from a BSP key that about a quarter of shipped maps do not have. On those maps "first flag captured" could land on the middle flag, and the overlay plugin had been carrying hand-derived permutation tables for the worst cases.

The module now reads the order from the game DLL's own control point master. The master claims its points two seconds of game time after the map loads, so the resolver polls from the module frame callback, matches each claimed point to an entity by private-data pointer, and commits only on a complete one-to-one match. It refuses a map with more than one master instead of guessing, and it follows the DLL when the DLL claims fewer points than the map spawns (one map spawns six and uses five, which had made capout detection impossible there). `dodx_cp_identity_resolved()` was added because module and plugin cannot swap in one step: a consumer carrying its own remap would double-permute against the new module and un-permute against the old one, and the native lets one plugin build be correct against either.

Three related fixes landed alongside. Control-point ownership is re-seeded after a round restart (the DLL resets it and broadcasts nothing extension mode can intercept, so from round two onward ownership was stale on every map with default-owned flags). `InitObj` no longer overwrites the BSP-seeded default owners with the zeros it carries at map start. And `dodx_area_get_bounds` / `dodx_get_user_bounds` expose capture-zone and player bounding boxes, so cap-break attribution could move from a radius around the flag prop to containment in the capture zone. The prop and its trigger are separate entities and on some maps are thousands of units apart, so no single radius was right. The bounds natives exist in DODX because the usual route, fakemeta, is not loaded on the fleet: a plugin that includes it compiles and then fails to load, which a first version of this change did.

### stats_logging Becomes the Capture Producer

Through August the stock `stats_logging` plugin grew a second job. Alongside the per-weapon `weaponstats` lines it now emits typed event streams for the stats daemon: a per-hit damage ledger, frag context (stance, scope, clip, positions), flag positions and state, periodic position samples, life boundaries, assists and cap-break context. The design rule throughout is that the plugin logs facts and the query layer classifies them. Late August added the observability contract that made the streams trustworthy: each half announces a manifest (producer version, schema number, capability list), every marker carries a producer sequence, and each half ends with a health record per stream giving attempted, enqueued, dropped and emitted counts, so the daemon can reconcile what it received against what was produced.

Extension mode supplied most of the early defects. Flag positions were emitted only for the map a server booted into, because the task was armed from a forward that runs before the map-change path wipes the task list (245 map loads, 5 emissions, all on the boot map). A task callback declared `stock` instead of `public` compiled, registered and never fired. The per-half health record was lost on overtime boundaries because the only signal there is the next match start.

### KTPMatchHandler 0.10.162 → 0.10.170: Overtime Attribution, Dead Code, and Who Pays for a Kick

- **Overtime and teardown cleanup (0.10.162-0.10.166, cut 08-14 to 08-17).** A run of fixes for bugs that only surfaced in overtime or after a `.forcereset`. An OT round had been treated as a first half in several places, and one abandoned mid-round restored as a second half. The go-live roster snapshot derived team identity from `g_currentHalf == 2`, which is never true in overtime (OT halves are numbered from 101), so a substitute joining on an even OT round was filed on the wrong team; the same code had been adding every spectator present at a second-half go-live to team 1's roster. The snapshot now takes the side from `team1_current_side()`, the helper the ready counts already used. A fresh `.ktpOT` had produced no Discord output at all, and a fresh match could edit the previous match's embed. 0.10.165 closed two admin hazards: a confirmation latch that could carry across a map change and execute without a second confirmation, and a `.tech` that could freeze the server inside the changelevel window. 0.10.162 made a continuation half with no match id refuse to start rather than play, and moved `.forcereset` and cancellation notices to the operations Discord channel.
- **The overtime break subsystem was removed (0.10.167, 08-18).** Its enable flag was assigned `false` at three sites and `true` at none: the functions that would have armed it were deleted when OT became changelevel-based, and everything downstream had been unreachable since, including a second localinfo writer that would have competed with the live one had it ever run. `.otbreak` and `.skip` stay registered and answer that breaks are not supported, because unregistering them would send the text to public chat as an ordinary say.
- **Auto-DC learned why the player left (0.10.167), then stopped charging teams for admin actions (0.10.168, 08-27).** `client_disconnected` had been declared with one parameter, discarding the engine's own drop reason. The disconnect log now carries a `kind` (`kicked`, `banned`, `quit`, `timeout`, `dropped`, `unknown`), classified from the raw `SV_DropClient` reason and read only when `drop` is true, since every other forward site passes an unterminated zero-length array. That release deliberately changed no behaviour and left the policy question open; the ruling came back as "kicked and banned, and nothing else", so 0.10.168 exempts those two kinds from the auto tech-pause. A team that loses a player to an admin action no longer has a 30-second countdown armed and its tech budget charged for it. The skip is logged and announced in game, because silence would read to the short-handed team as the auto-pause having failed. The same release fixed a second disconnector during an active countdown losing their rejoin score snapshot.
- **The anti-cheat match announce finally carried the match type (0.10.170, 08-30).** The backend had accepted a `matchType` field since the column existed, but no release had ever sent it. The wire vocabulary is a second helper rather than a reuse of the existing type-key function, whose different spelling is the `ktp_match_side_map` forward's ABI. Both anti-cheat request bodies gained a compile-time worst-case byte budget, since `formatex` truncates silently.
- **Test-mode containment (0.10.167-0.10.169 on the test branch).** Three fixes so consecutive bot-driven test matches in CI cannot leak stats rows or telemetry state into each other. Production teardown is unchanged by all three. The integration branch and `main` each cut a 0.10.167 and a 0.10.168 in this window, so those two version numbers appear twice in the changelog.

### KTPCvarChecker 7.33 → 7.37: Watching the Netcode Settings Without Enforcing Them

The checker gained a log-only observation layer beside its enforcement tables. **7.33 (08-26)** samples `cl_lc`/`cl_lw` from userinfo and logs transitions: the two flags stay unenforced (either one at 0 is a self-handicap on the shooter), but the engine skips lag compensation entirely when either is 0, so hit-registration complaints needed the fact on record. **7.34 (08-29)** added `rate` and `cl_updaterate` the same way. **7.35** added the first check that looks at a relationship between two cvars: `NETOBS_INTERP_LOW` fires when a client's `ex_interp` sits below one packet interval, leaving it nothing newer to interpolate toward. It also introduced an observe-only tier, cvars queried once and logged but held outside `gs_cvars` because everything in that array is corrected to a value. **7.37 (08-30)** made the pairing check compare against the packet interval the engine will actually serve (after its `sv_minupdaterate`/`sv_maxupdaterate` clamp) rather than the one the client asked for, and tightened an epsilon that had been three orders of magnitude larger than the representation error it was sized for.

**7.36 (08-30) fixed a name-corruption bug this work had introduced.** KTPAMXX runs `client_infochanged` while it still holds a pointer to the player's name inside the engine's four-slot rotating info-value buffer, and copies the name out only after the forward returns. The new userinfo reads pushed the per-event total past four, the name's slot was recycled, and every consumer of the AMXX name cache saw the player's name as their own `rate` value. Scoreboard names were never affected. The forward now does zero userinfo reads: it sets a per-player dirty flag that the already-running rotation task consumes outside the forward. A one-shot task would not have worked as the carrier, because extension mode clears the task manager mid-activation. The permanent fix belongs to the core (copy the name before running the forward) and shipped there separately; 7.36 stays as defence in depth.

This repo has no Pawn test harness and cannot have one without a live server, so 7.37 also started the **Source Invariants** CI workflow: Python gates that read the tables and branches out of the `.sma` and assert the shipped source still carries each fix, each rule with a mutation control that must fail.

### The Small Plugins: One AmmoX Writer, and Builds That Say Where They Came From

- **KTPPracticeMode 1.4.9 and KTPGrenadeLoadout 1.0.12 (cut 08-15; the loadout plugin reached the fleet 08-26, with a practice-mode build fielded the same night)** dropped their manual `dodx_send_ammox` call. Both plugins had been sending their own `AmmoX` at a hardcoded ammo slot after setting grenade ammo, which was only ever needed because DODX also wrote the "last sent" counter and so suppressed the game DLL's own update. DODX 2.7.29 stopped writing it, and the DLL now emits the message itself for the slot it actually wrote. The constants were correct; the defect was ownership, two unsynchronised writers of one client counter. The plugins had to ship with or after the module, never before it.
- **Build provenance across every plugin repo (08-18 to 09-17).** The same fixes landed in each repo's `compile.sh`. A failed build now prints a greppable failure banner and a success sentinel, because callers pipe the script and the shell reports the pipe's status. An unresolvable git SHA is no longer silently baked as `unknown`: building from a git worktree under WSL cannot resolve the repo (the worktree's `.git` file holds a Windows path), the old fallback swallowed that, and the artifact could not say where it came from. `KTP_BUILD_TIME_OVERRIDE` makes a build replayable: the build time is stamped per minute into the `.amxx`, so the same commit built a minute apart produced different bytes, and with no rollback copies kept on the fleet a lost artifact could not have been rebuilt to its own checksum. Stale tracked compiler and plugin binaries were removed from repo roots (KTPCvarChecker's tracked `.amxx` was twenty-four versions behind its source, and the install instructions pointed at it).
- **KTPAdminAudit, KTPFileChecker, KTPScoreTracker, KTPGrenadeDamage:** no functional releases in the period; for the first three, the builds fielded in the 08-11 plugin wave are still current. KTPFileChecker's repository was made private during the period. KTPScoreTracker had a reported control-point index mislabelling investigated and closed as not reproducing: DODX already guarantees that the array position it forwards is the game DLL's own index, and the "fix" would have introduced the off-by-one it described. The invariant is now stated in comments at the cache site.

### HLStatsX 0.3.6 → 0.3.12: Correlation That Cannot Lie Quietly

The daemon's second half of August was spent on one class of defect: a marker that arrives late, or without the line it describes, and silently attaches itself to the wrong row. 0.3.6 through 0.3.8 (08-16) made a `frag_context` marker claim a frag row exactly once (`frag_context_recorded`, migration 012), in FIFO order within the producer's own second, after a case where the stock kill line was lost over UDP and the surviving marker rewrote an older kill by the same players with the same weapon. 0.3.7 refreshed the already-aggregated headshot count when a context arrived just after `KTP_MATCH_END`, and 0.3.8 pinned KTP-owned tables to the stock tables' collation (migration 013) after MySQL 8's default made a join on `match_id` fail.

0.3.9 and 0.3.10 (08-17 to 08-22) applied the same rule on the objective side. `break_context` gained its own claim column (migration 018) because a dropped `cap_break` line let the next marker overwrite the player's previous break, and that UPDATE matched a row, so nothing reported it. `is_capout` became nullable: a break whose context never arrived had been stored identically to a break measured as "not a capout". The same releases added the first producer-clocked ledgers: flag ownership (`KTP_FLAG_STATE`, migration 015), life boundaries (migration 016), producer match/half/clock columns and the canonical `ktp_assist_events` (migration 017), and the match type on `ktp_matches` so retention can select by it (migration 014; an absent type stays NULL and is never eligible for a purge). Every buffered player marker moved to a side-effect-free identity path, because the upstream `getPlayerInfo` could disconnect an in-memory player when a delayed marker named an older userid.

0.3.11 (08-22) taught correlation the DoD alternate-fire weapon names (rifle butts, bayonets, scoped variants) that DODX reports and the stock log does not. 0.3.12 (08-24) separated two questions one column had been answering: `frag_context_recorded` means a marker consumed the row, and the new `frag_context_certified` (migration 020) means every property on it validated. Blank or non-numeric properties had been numifying to 0, so a blank `k_prone` read as "standing" and a blank `k_clip` as an empty magazine. They are now reported as `KTP_BAD_PROPERTY`, the row is still written, and only the certification is withheld.

### HLStatsX 0.3.13 → 0.3.15: The Capture Contract

0.3.13 (08-25, with KTPAMXX `stats_logging` 1.17.0) introduced the mechanism the rest of the season's stats work hangs on. At the start of each half the producer sends a manifest naming its version, a schema ordinal and its capabilities; at the end it sends health rows with its attempted, enqueued, dropped and emitted counts per stream. The daemon persists the manifest, counts what it received, accepted and rejected, and writes the reconciliation to `ktp_capture_health` (migration 021). Every marker carries a producer sequence, so a gap is visible per stream instead of being inferred from a low row count. The same release stopped publishing an absence as a measurement: `ktp_match_stats.damage` had been written as 0 for every player in a half with no damage ledger, and it is now NULL there while a player who dealt no damage in a captured half still records 0.

0.3.14 (08-25) finished the August parser fix. An empty quoted field had been stored as a present empty string, which defeated every `// default` downstream; it is now absent from the property hash. 0.3.15 (08-27) added schema 22: append-only objective-attempt and grenade-entity ledgers (migration 022), accepted only after a persisted manifest authorizes them for that exact server, match and half, with a manifest fingerprint so a non-identical replacement revokes the prior authorization. Schema 23 followed on 08-31 (migrations 024 and 025): authoritative team transitions, and position samples carrying explicit alive/spectator state plus the SHA-256 of the map the server was actually running. Migration 023 (08-30) added `headshot_observed`, so a headshot rate can be scoped to rows where the producer could observe one.

### The August Alarm and Vendoring Fixes

Two changes landed in the same weeks without a version cut. Every alarm in the daemon had gone through `printEvent`, whose gate depends on `DebugLevel`; it worked only because the live config happened to carry level 1. `printAlarm` now bypasses the gate for the bounded, data-loss class (a silent stream, an unseeded action), and `KTP_CAPTURE_STREAM_SILENT` warns at health time when a stream a busy half cannot honestly lack reports zero attempts, the shape a producer-side wiring break had been taking while its ledger sat empty. The repo also began carrying the seven upstream HLStatsX:CE library files `hlstats.pl` loads at runtime, byte-identical to the pinned upstream ref, with a selftest that every loaded file is committed.

### Discord Relay: Rotation Window, Per-Caller Keys, Threads

The relay changed three times after its July hardening. A lockfile-only redeploy on 08-17 cleared four production dependency advisories. On 08-19 it gained `RELAY_LEGACY_SECRET`, a second accepted secret for the length of a rotation window, with a log line on every legacy hit; the fleet re-reads its relay secret only at the nightly restart, so a hard cutover would have stranded every caller for up to a day, and the log going quiet is what shows a window can be closed. `RELAY_KEYS_JSON` (merged 08-29) gives each caller its own secret and its own list of role and user IDs it may mention; a scoped caller that asks for anything else, including through `parse: ["everyone"]` or `replied_user`, gets a 403 before the request reaches Discord. Callers still on the shared secret keep the old unrestricted passthrough, and an entry with an empty secret is dropped at startup because it would otherwise match a request with no header at all. `POST /thread` (merged 09-03) creates a thread on a channel or from a message; its first consumer is the league website's roster-vote flow. A build gate with `node:test` coverage of the auth paths was added on 08-18.

### Infrastructure Repo: Secret Scanning and the Address Scrub (08-18 → 08-21)

The credential rotation that closed in early August left a tooling gap behind it: GitHub's own secret scanning matches registered provider formats only, so a generic password passes it while the security tab reads "protected". `scripts/ktp_secret_scan.py` and the `secret-scan.yml` workflow (08-18) scan by *value* instead: literal credential values from an inventory that never lives in the repository, live and retired alike, since a retired value still marks a commit as having leaked. A clean result must carry proof it could have been dirty: the scan plants a canary in every file format it claims to read, and a scan whose self-check fails exits with its own code rather than passing. In the same week the fleet's literal host addresses were replaced by placeholder tokens across docs, comments and the changelog (08-19, 08-21), leaving only the automation host tables that cannot run on a token; the FileDistributor's deploy key was moved out of the web docroot on the provisioning path (08-21); and a TECHNICAL_GUIDE rewrite that had been stranded on a branch was landed on `main` (08-19).

### Backups That Are Read Back (08-23 → 08-31)

The demo archive gained an offsite copy to provider-diverse hosts (`ktp-demo-offsite.sh`, 08-23; a generic `push-offsite-archive.py` and support for rsync-only targets followed by 08-31), and `ktp-restore-test.sh` (08-24) added the half a backup job normally skips: restoring the dump into a scratch database and comparing per-table row counts against the live one, so "the backup was written" stopped standing in for "the backup can be read". Its first version demanded equality with a database that is still being written and reported a working backup as data loss; the comparison is now directional. `docs/BACKUP_SCOPE.md` records what is and is not covered. A dated purge for backup files that still carried retired credentials landed 08-26, after a census showed the first version of its path list would have destroyed files that were still needed.

### The ABI Wave and the Tools It Exposed as Missing (08-24 → 08-27)

The late-August engine/core/module wave was the first run under a written pre-wave review (`docs/REVIEW_2026-08-24_ABI_WAVE.md`) and it surfaced three gaps in the deploy tooling, each closed the same week:

- **Single-instance staging.** `stage-wave.py` gained `--ports` (08-24), so a soak can be staged to one instance with the attribution gate, mode-match and md5 verify all scoped to the same set. A port that is not an active instance is fatal rather than silently dropped, and the output says `NOT A FLEET WAVE`.
- **A re-sync tool for the Tier-2 runner.** The stack-drift detector alerted within hours of the wave, exactly as designed, and nothing existed to act on the alert: the release checklist's "re-sync the runner (above)" pointed at no section. `sync-runner-stack.py` (08-27) mirrors the runner from a live fleet instance, importing its file list from the drift checker rather than restating it. The checker itself began reporting how long each mismatch had been drifting, so a routine post-wave lag stopped paging like a neglected runner.
- **Loud swap failures.** A failed `.new` swap in the nightly restart had been logged and otherwise ignored; Discord could report a green restart over a half-applied wave. The run now forces the status off green, names every unswapped file and exits non-zero, deliberately without aborting the server start (a down server is worse than a partially applied one). `ktp-verify-post-swap.sh` re-derives the same globs for the morning after.

The same week reconciled the per-host restart-all scripts, which had drifted into two incompatible variants (one of which exited at the first healthy server and still addressed an instance deleted in July), by deriving the instance list at run time and regenerating from one source.

### LAN Tooling

Post-event fixes to the LAN stack landed 08-16 and 08-17: `lan-web` refuses to revoke the last master account and records admin mutations that had left no trace, the deploy guard was made aware of what an rsync `--delete` would remove, and the demo-site builder reads the live LAN database and stops on a failed roster query or a missing demo source. The LAN and local config templates were later brought in step with the fleet's rate-limit cvars (10-05, 11-03).

### The League Site Becomes Part of the Stack

The league website (ktpleague.gg, private repo) had been a separate project; from mid-August it became the place the infrastructure reports to. Registration, rosters, the schedule and the playoff bracket were already there for the Season 10 launch (site-side launch branch merged 08-15). What changed for the stack is that data produced by the fleet started landing on it: a reworked servers page showing live match cards per instance (08-15, reworked 08-24 with copy-to-connect lines and an explicit freshness state), the site-side half of a player stats ingest (08-14), and the anti-cheat's two player-facing pages, a player's own evidence access and the opt-in hardware setups page, moved off their standalone sites onto the league site with Discord sign-in (08-14).

Two operational pieces followed. Support tickets moved onto the site (08-24 to 08-26), which retired the old standalone support host; the support poller on the data server was repointed to push the public server-status document to the site instead (KTPSupportWeb, captured into version control 08-29, push merged 09-14). And on 08-27 the site adopted a deploy train: merges accumulate on main and a standing pull request lists what is undeployed, so shipping is one deliberate merge by the operator rather than a side effect of every commit.

### Anti-Cheat (High Level)

The 0.7.x client line ended badly and usefully. 0.7.9 was published 08-27 and withdrawn 08-28: it had been built from a clean checkout that lacked a required local config file, the build skipped the embed silently, and the client failed before its first window. 0.7.10 (08-29) was the same code built correctly, plus build-side checks so the same artifact cannot be produced again.

### KTPDemoAnalyzer: Season 9 Stats Reconstruction

The private demo-analysis repo gained a test suite, CI and a second purpose in late August: reconstructing Season 9 match statistics from recorded HLTV demos, with a staged loader that refuses a colliding load rather than replacing half of one.

### Ruleset: Season 10 Amendments

The public ruleset (KTP_Documentation) was brought into line with how match night runs on the new site: a regulation scheduling deadline (§5.4.a, 08-16), §2.7/§5.6/§5.7 reconciled with the site's flows (08-19), §1.13 rewritten to state the BYE and forfeit rules as played (08-22), standings order and tiebreakers (§1.14, 08-24), and §1.15 making the English text controlling (08-24). Spanish and Portuguese rulesets were added 08-31, with a CI job that records translation debt when the English text moves.

---

## September 2026 - Season 10 on Instruments

**Focus: Season 10 opened in the second week of the month, and most of September's work was making what happens in a match measurable before anyone argued about it. The engine gained per-interval network and lag-compensation records, DODX and the stats plugin gained a per-shot stream, and the daemon learned to ask a game server to resend what UDP lost. Match reports generated from that data started publishing to the league site. On the operations side the deploy path acquired a memory: a ledger of what each wave staged, a manifest of what each host has installed, and a guard that refuses to run fleet tooling from a stale checkout. FastDL moved to HTTPS on a hostname.**

### KTP-ReHLDS: build numbers after `.931`

`.931` was the last engine cut given its own CHANGELOG version. The engine's version string had always been generated at build time as `3.22.0.<git commit count>-dev` (`appversion.sh`), so the banner already ran ahead of the hand-assigned release label. From September on, engine builds are identified by that generated number (`3.22.0.990-dev`, `.1016`, `.1030` and so on), their changes accumulate under `[Unreleased]` in the CHANGELOG, and the record of what is live is the fleet version table keyed on the binary's checksum. The number is derivable from the commit baked into the binary (`git rev-list --count <commit>`), which is what makes it usable as a label.

### KTP-ReHLDS: `sv_maxunlag` clamp magnitude, a shadow ceiling, and the `rewind:` record (merged 2026-09-03, build 990)

The `net:` line gained `maxunlag_hits` and `maxunlag_excess_worst`: how many rewinds the `sv_maxunlag` ceiling clamped in the interval and the worst latency it clamped off. A clamped rewind lands short of where the client shot, and a bare count cannot tell 5 ms over the ceiling from 700 ms over.

`sv_maxunlag_shadow` (default `0.0`, off) was added to size a ceiling change before making it. Set to a candidate ceiling, it reports how many rewinds that ceiling would have placed elsewhere (`shadow_hits`) and the peak divergence (`shadow_worst`). It is arithmetic on values the live pass already computed and writes only to counters; no second rewind runs and live behaviour does not change. This is the same measure-first method that validated `sv_unlagsamples 20 → 1` in June. HLTV proxies set the lag-compensation userinfo keys and so tripped these paths; they were excluded the same day.

A new `rewind:` line answers a different question from `net:`: whether the rewind that judges a shot actually happened. `miss` counts packets where the frame history could not reach the target time, in which case no target is rewound and the whole packet is judged against present-time positions. That was a total lag-compensation failure for the packet and was counted nowhere. `skip`, `depth_worst` and `dist_worst` report targets dropped from an otherwise good rewind, how far back it reached, and how far it moved a target. `drops` and `latzero` were also attributed to a worst slot with its own count, since a burst concentrated on one client and the same total spread evenly are different problems.

The sampling code moved into testable helpers (`ktp_nettelemetry.h`), and the engine's cppunitlite suite ran in CI for the first time in this fork. It needs a Debian 11 container: a bundled 32-bit library references a private glibc symbol removed in glibc 2.34.

Build 990 carried this to the fleet in early September, and `sv_maxunlag_shadow 0.5` was set fleet-wide on 2026-09-11 to measure a 0.5 s ceiling against the live 0.3 s one.

### KTP-ReHLDS: CI produces a downloadable engine (2026-09-08)

The 32-bit build job now uploads `engine_i486.so` and `proxy.so` as short-retention artifacts. Nothing in the repo had ever published a binary, so the infrastructure smoke lane had no candidate engine to boot before a build reached a server. The same week the Debian 11 test container's package sources went end-of-life and `apt-get update` began exiting non-zero; the job moved to the snapshot archive, with retries.

### KTP-ReHLDS: delivered update rate, the hit-registration telemetry batch, and `sv_unlag_estimator` (merged 2026-09-12/13; build 1016, fleet 2026-09-21)

`updates` / `updates_worst` count the client updates the server actually sent. `SV_SendClientMessages` books the next send off the frame an update went out on, so on the fleet's 1 ms frame grid a requested `cl_updaterate 102` waits ten whole frames and delivers a phase-locked 100 per second. That had been argued from arithmetic twice with two different answers; now it is counted.

An analysis of the first weeks of `net:` data found existing fields answering the wrong question in four places, and one batch corrected them. Packets from clients that are still loading were split out (`connecting`): they had owned the 23 to 45 second `latency_worst` maxima. `subinterval` separates packets whose round trip fit inside one update interval from genuine no-sample `latzero` packets; one LAN-speed player had been about 90% of `latzero`. `synth_ms` measures movement the server ran from stale input or skipped, which `drops` overstated for every client using command backup. `lat_pop` / `jit_pop` bucket all loaded clients by latency and spread, since a `_worst` field names one client when the question is how many. A `net_session:` line rolls each connection up at disconnect. New fields were appended after the last existing one; `latzero`, `latency_worst` and `jitter_worst` change meaning at this build and their series are not comparable across it.

`sv_unlag_estimator` (default `0`) is an alternative latency estimate for the rewind, built for an A/B. At `sv_unlagsamples 1` the rewind depth is one packet's ping, so it follows every spike, and a client with a round trip of a few milliseconds computes a non-positive ping on many packets and is rewound by nothing. With the cvar on, `SV_CalcClientTime` takes one sample per acknowledged frame, uses the median of the last five positive samples, keeps the last good value instead of returning zero, and moves at most 20 ms per packet. With the cvar off the function is the stock one, and a unit test holds that by running it against a verbatim copy of the pre-change function and asserting bit-identical results. On an instance with the estimator on, the `net:` latency fields and the `rewind:` depth fields describe the estimate and not the network, so an A/B is judged by within-shooter hit share only (documented 09-29).

### HLTV proxy: demo tail flush and a build path for `proxy.so` (merged 2026-09-26/27)

An HLTV demo ended before the half it recorded. The demo writer runs behind the proxy's incoming stream, so the most recent stretch of a level lives only in the proxy's frame buffer, and `World::NewGame` frees that buffer on the next level's server info. An idle rotation hides this because the server sits at intermission long enough for the writer to catch up; a match `changelevel` at half end does not. `Proxy::FlushDemoBuffer` was added to write the remaining frames, with their director commands, before the buffer is reset. Live spectators are untouched.

`build_proxy.sh` gave `proxy.so` a committed build path. It builds in a container matching the data server's distribution and refuses the artifact if it references a glibc symbol version above the target's, carries a newer glibc ABI tag, or changes its `DT_NEEDED` set. A proxy built on a newer distribution loads where it was built and fails on the target, where all HLTV instances share one file; the failure would only show at their next scheduled restart. `--verify <file>` runs the same checks on a binary the script did not build.

A follow-up measurement in October showed the flush was writing no frames in practice. Five different paths through it write nothing and the demo file cannot tell them apart, so on 10-13 it gained one console line per level change naming which path it took. The repo records no resolution of the short tail at the time of writing.

### KTP-ReHLDS: header-drift gate covers the third `rehlds_api.h` copy (2026-09-26)

The header-drift job compared the engine's `rehlds_api.h` byte-for-byte with KTP-ReAPI's mirror. A third copy, bundled in KTPAMXX and compiled into DODX and the AMXX core, was watched by nothing in this repo. A mid-vtable insert landed in the engine and mirrored into ReAPI would pass the byte-diff while every DODX hook past the insert bound to the wrong function. The bundled copy is deliberately shorter than the engine's, so equality cannot be the test. The job now checks, per ordered ABI surface, that each member the consumer declares sits at the same index with the same parameter count in the engine, and that the consumer is never longer.

### KTP-ReHLDS: `[KTP_PROFILE] push:` blocked-pusher counter (merged 2026-09-29; build 1030, fleet 2026-10-01)

Players reported getting stuck in doors, and nothing server-side recorded it. `SV_PushMove` and `SV_PushRotate` are the only engine paths that call the game's `pfnBlocked`; each now also bumps a counter. The `push:` line reports blocked frames split by push type, `episodes` (runs of consecutive blocked frames on one pusher, which unlike the raw count does not scale with frame rate), distinct pushers, and how many blocks had a player as the victim. No physics changed. This opened two months of door work, summarized under October and November.

### In-tree plugins documented as byte-reproducible; build from a clone, not a worktree (2026-09-17 to 09-18)

Measurement established that the plugins built from this repo (`stats_logging`, `admin`) rebuild bit-for-bit, because `plugins/compile.sh` generates no `build_info.inc` and so bakes no timestamp, unlike the standalone plugin repos whose own `compile.sh` stamps a per-minute build time. The repo's `CLAUDE.md` records this together with its limit: nothing pins the `amxxpc` binary, which is a build output. The same week documented that the build must run from a real clone. `support/Versioning` opens `.git/HEAD` as a path, a worktree's `.git` is a file, and the build dies before compiling anything while a piping caller still sees exit 0.

A core rebuild from `main` was fielded 2026-09-21; its only core-source delta was a comment.

### `register_message` and `set_msg_block` refuse loudly in extension mode (merged 2026-09-29, fleet 2026-11-11)

In extension mode these natives only wrote tables that the Metamod message hooks read. The ReHLDS `IMessageManager` handler serves `register_event`, core handlers and module handlers, and never consulted them, so a registered message hook was never called and a block blocked nothing, while both natives returned success. The bot lane measured 783 `register_event("AmmoX")` dispatches against zero for `register_message` on the same server. Both now return 0 in extension mode, store nothing, and log one line per distinct call per plugin naming `register_event` as the replacement. It is a log line and not a native error because an error would abort the rest of the caller's `plugin_init`. Metamod mode is unchanged. `stats_logging` had already moved its `AmmoX` path to `register_event`; the remaining fleet callers ignored the return value and only gained a log line.

### DODX on the Fleet 09-04, and the First Capture Release (09-10)

The control-point work reached the fleet on 09-04 in the same restart as an engine build. From this point DODX is cut from `main` under one `product.version` with the commit count as the fourth field, so builds are told apart by that count and by checksum.

**stats_logging 1.19.2** (fleet 09-10) was the first fleet release of the capture producer. It was cut from an older base on purpose: `main` already announced the next schema number, the deployed daemon did not accept it, and a daemon that sees an unknown schema refuses the whole manifest and drops every gated stream for the half. That asymmetry shaped everything after it. New streams are gated on a capability name, which costs only the stream a daemon cannot read, and the schema number moves only when an existing stream's storage contract changes, daemon first.

### The Shot Stream and Per-Shot Diagnostics (09-09 to 09-15)

A shot-context stream was added ahead of the season's first match day (09-13): one row per weapon actuation from the `dod_client_weapon_fire` forward, with the shooter's position and facing. It has its own ring buffer and one-second flush, because the shot rate in a fight is an order of magnitude above what the shared buffer was sized for and a burst must not evict a damage line.

On 09-12 and 09-13 DODX gained `dodx_get_shot_target` (later `target2`) and registered the `SV_EstablishTimeBase` hookchain for the first time. Together they record, at the instant a weapon trace resolves, the target's health, dead flag and team, the shooter's team, ping and loss, how many traces the usercmd produced, the trace fraction and solid flags, the client's interpolation and dropped-command figures for that packet, and the shooter's own stance, punch angle and speed. The purpose was hit registration: a trace that struck a hitbox and produced no damage row has a small number of ordinary explanations (the target was already dead, was a teammate, could not take damage, or the trace started in solid), and only the state at trace time separates those from the unexplained remainder.

The diagnostics are opt-in. `ktp_stats_shot_detail` defaults to 0, and because DODX knows a match id but not a match type, the policy lives in KTPMatchHandler's `ktp_shot_detail_types` bitmask, default 12-mans only. The module and plugin halves reached the fleet in mid-September, module first, since the plugin binds a native older modules do not export.

Two smaller DODX fixes from the same week: the per-type sequence space was scoped to (match, half) so a mid-half context re-open could not restart numbering, and `dodx_reset_all_stats` now clears the cached objective score. That cache had survived the reset, so the first score message of each half computed its delta against the old value and booked a negative score onto whatever weapon the player held.

### Capture Expansion and Gap Repair (09-16 to 09-22)

Two expansion waves widened the capture. The first added fields to existing streams (objective-attempt progress among them). The second added three low-volume streams: score events from the engine's own score attribution, a duel matrix, and player state. A grenade throw stream followed, giving the throw with the thrower's position and view angles. **1.23.1** reached the fleet on 09-18 and **1.23.2** on 09-19; the second existed because the plugin had never registered with the version-report command, so runtime deploy verification had been reporting green for a wave whose only artifact it could not see.

The first match with people in it on the new build reconciled every stream exactly and still had wrong values in three of them, each a misreading of module semantics that bot runs could not expose (bots never receive the HUD reset that clears per-life stats, for one). 1.24.1 through 1.24.3 fixed them.

**1.24.0** added gap repair: every tracked line is kept in a retention ring keyed by stream and sequence, and when the daemon sees a hole it asks for the missing sequences over rcon and admits the resent line only while it is still missing. That closed a measured transit loss of roughly 0.1%. **1.24.4** re-logs the manifest every ten seconds while a half is live, after two halves lost their single manifest packet and with it every gated stream. **1.24.5** began stamping whether the round was actually running on each life boundary, a column that had been reserved since the table was created and never written.

### The Move Census (fleet 09-28)

**stats_logging 1.25.0** and a matching DODX build added a second per-usercmd sensor beside the aim sampler: a census of movement state per player, including the footsteps the server actually emitted. The footstep half needed a new hook. ReAPI already exposes the engine's sound chain to Pawn, but that would dispatch a forward for every sound on the server; DODX registers the same chain and rejects everything except movement-code player sounds with a single integer compare, never entering the VM. Like the aim sampler, it records and applies no threshold. Later cuts through October refined what each census row counts.

### Schema 25 and the Round-Freeze Fixes (late September to 10-05)

Schema 25 (stats_logging **1.26.1**, fleet at the end of September) put the round clock on score rows and dropped two shot fields. Three defects surfaced once KTPMatchHandler began actually pausing DODX for the round freeze. A round-winning capture starts the freeze inside the quarter-second window in which DODX defers a score event to resolve its control point, so the deferred send waited out the freeze and the winning capture was logged with no flag and the wrong clock; DODX now sends a deferred score ahead of the pause gate. The plugin's grenade-throw path had been registered with `register_message`, which is never dispatched in extension mode, so every throw so far had come from a half-second poll (**1.26.2**, fleet 10-03, moved it to `register_event`; the core now refuses and logs such registrations). And once that path ran, a round restart logged a throw for every player holding a grenade, because the respawn strips it through the same message (**1.26.3**, fleet 10-05).

### KTPCvarChecker 7.38 → 7.42: The Correction That Failed Its Own Bound, and a Gate on `.ready`

- **7.38 (09-08): the enforcement write-back sent values that failed the check they were correcting to.** Corrections were formatted with `%.3f`, and AMXX's float formatter truncates rather than rounds, so `0.01` (stored as `0.0099999998`) went to the client as `0.009`, came back as `0.009`, failed `>= 0.01`, and after three attempts the player was announced as blocking enforcement, for the value the plugin had just given them. The 7.22 "float precision" nudge of the `ex_interp` floor to `0.009` had only moved the problem down one digit. It was also FPU-dependent: the 32-bit core runs the formatter on x87, where `0.5` prints as `0.499`, so a core rebuild could move any bound from safe to looping. Corrections now send the bound's own table string, the `ex_interp` floor returned to the published `0.01`, and a CI gate runs every bound through a model of the formatter on both FPU modes.
- **7.39 (fleet 09-10)** lowered the `cl_bob` ceiling to match the published list. **7.40** removed five enforced cvars the DoD client does not register: a query for an unregistered cvar answers `Bad CVAR request`, which parses to `0.0`, and all five were enforced at `0`, so every client had always passed. A table-shape gate now carries a refusal list of names known absent from the client.
- **7.41 with KTPMatchHandler 0.10.172 (fleet 09-14): a client blocking cvar corrections cannot ready for a match.** Until then the "blocked" state (typically `cl_filterstuffcmd 1`, so corrections never apply) produced a warning that nothing enforced. The checker now exposes it through a `ktp_cvar_get_blocked` native and the match handler refuses `.ready` on it, naming the cvar and the fix; the player is not kicked. Go-live is also held while a blocked player sits on a team, ready or not, and the hold can always be retried once the player fixes the setting, moves to spectator or leaves. `ktp_blocked_cvar_match_types` chooses which match types refuse (default: every type except scrim; `0` disables). Blocks survive the halftime map change for the same SteamID, since otherwise a blocked player could ready in the first seconds of the next half before being flagged again. The checker stays optional: the handler binds the native through a native filter and checks that the checker is actually running before each call.
- **7.42 (cut 09-18): a sub-floor `ex_interp` is corrected but never becomes a block.** `0.009` had been a legal value until 7.38 moved the floor back, so players carrying it were blocked overnight, and once 7.41 gave the blocked state teeth that stopped matches from starting. The exemption is scoped to the floor of that one cvar; a value above the ceiling still blocks.

### KTPMatchHandler 0.10.171 → 0.10.177: Telemetry Accounting and the Go-Live Signal That Never Fired

- **Shot-registration diagnostics gated by match type (0.10.171, 09-12).** `ktp_shot_detail_types` is a bitmask of match types that raises the stats plugin's shot-detail cvar for the life of a match. The policy lives in the match handler because DODX exposes a match id but no match type. It is raised at round-live, forced to 0 in the shared teardown notifier and again at plugin init. The first implementation hooked a task that is defined but never scheduled; the exclusion test passed anyway, because zero diagnostics is exactly what a working gate produces on an excluded match type.
- **The weapon-fire upload sent some players' shots twice and others never (0.10.173, fleet 09-15).** The flush walks player slots from a rotating start cursor, but derived each step from the cursor while also advancing it, so the walk jumped. The payload's loss counters read clean throughout. The walk now reads its start slot once, and an accounting tripwire logs when emitted plus truncated shots do not equal the buffered count.
- **A lost match announce is retried and named (0.10.174, 09-24).** The announce to the anti-cheat backend had been one request per half with no retry, reporting through a callback shared with every other request, so a dropped announce left neither a backend row nor a log line that identified it. It now has its own callback logging match id, endpoint and attempt, and an unconfirmed announce is re-sent on the existing 30-second flush until confirmed or a bounded budget is spent. A short exponential backoff was rejected because the measured losses clustered on whole evenings.
- **Go-live moved to the real round start (0.10.175-0.10.177, fleet 10-03 and 10-05).** The plugin pauses stats after the clan restart and waits for the game's `RoundState=1`, with a fallback timer. Measured across the fleet, the handler had never run on any instance: it was hooked with `register_message`, which extension mode does not dispatch. The fallback was a fixed 5 seconds against a 10-second clan timer, so every match had gone live about five seconds early and warmup kills from the end of the countdown were counted as match stats. 0.10.175 sized the fallback from `mp_clan_timer`; 0.10.176 re-hooked with `register_event`, so go-live now happens on the real signal, with warmup-round signals during the countdown ignored. That also activated the between-rounds freeze pause for the first time in production, which required a stats-daemon change to be live first. 0.10.177 put `.restarthalf` on the same shared go-live path, the one start that 0.10.175/176 had not covered. The dead `msg_TeamScore` handler was removed for the same reason, and would have doubled the first-half score had it ever run.

### KTPFileDistributor: Build Gate and the 1.2.x Line

The distributor got a compile gate and an SSH.NET bump for a published advisory on 08-18, then three releases in two days. **1.2.0** (09-11) added per-target `includePatterns` and `excludePatterns` in `servers.json`: a path a target does not accept is neither uploaded to it nor deleted from it. The need was the FastDL docroot, which is public over HTTP and FTP and had no reason to receive server configs. **1.2.1** (09-12) fixed a defect present since 1.0.0: `WatchPatterns` defaulted to `["*.*"]`, and .NET's configuration binder appends configured list items to an existing default instead of replacing it, so every deployment watched every file whatever its config said. That is how an editor backup and `sed`'s temp file had been replicated fleet-wide in early August. The default is now empty, and each target's filters are logged at startup, because a misspelled key deserializes to an empty list and fails open. **1.2.2** (09-12) stopped a target that a filter excludes from a whole batch from rendering in Discord as a real upload that finished in 0.0 s; it is reported as skipped and counted apart.

Two config changes rode behind the releases. The FastDL target became an allow-list (09-18): a deny-list gates only the extensions someone already thought of, which `*.tga` demonstrated when it was added to the watch list and published itself. And the two per-instance hostname configs were excluded on every game-server target (09-28), after a single touch of the watch tree's copy had given all 24 instances the same hostname file. 1.2.2 with both changes was restarted into service on 2026-09-28. `*.amxx` left the default watch list on 10-05, since plugins ship through the wave tooling and the tracked template would have re-armed a second, unledgered plugin path on a fresh install. A November docs pass recorded the measured timing from the service's own journal: a 5-second debounce, then some tens of seconds of fan-out for one small file.

### HLTV Renamer: The Silent Wedge and the Windows With No Close

On 2026-08-25 the demo renamer stalled for 53 hours on a half-open SSH connection. The SSH library's timeouts cover the handshake only, the poll loop is single-threaded, and systemd reported the unit active throughout, so nothing restarted it and the cleanup sweep purged two days of match demos unrenamed. The fix (08-28) added an SSH keepalive and per-operation timeouts, reordered the exception handlers so a timeout is no longer filed as "log absent", and then closed the gap the first fix left: a loop that iterates while every read fails still rewrites its state file on schedule. The state file now carries a per-host stamp of the last poll that actually read that host, the data-server health check alerts on it, and an installer check verifies the guards are live and not merely installed.

A second loss class was fixed on 09-11. The plugin logged `MATCH_WINDOW_CLOSE` only at match end, so a cancelled second half or a force-reset left the window open; the renamer abandoned it and the demo was swept. Now a different match opening on the same HLTV port bounds the orphaned window, and a window nothing bounds is flushed with only the recording that was live at its open. The same day added an alert for a proxy that is up but never connected to its game server, and `hltv-restart-all.sh` now waits for each restarted proxy to log a connect line before counting it green.

### HLStatsX: Shot Events and the September Expansion

`ktp_shot_events` (migration 027, 09-09) records one row per weapon actuation and was the first stream sized to threaten the daemon's single thread, so it was also the first written as batched multi-row INSERTs; position samples followed the next day. It was compressed ahead of Season 10's first match day (09-13) and exposed three whitelist defects on the way: schema comparisons written as `== 23` that a schema-24 manifest would have failed, dropping every position sample fleet-wide; a capture-health allow-list that did not name `shot`, leaving the highest-volume stream with no drop detection; and a `deployed` column whose producer side had never compiled. Each stream now has a selftest asserting it is named in every hand-maintained list that gates it.

Releases 0.3.17 through 0.3.21 (merged 09-16) filled the shot row out (dedup key, target state, resolved target player, shooter stance and movement; migrations 028 to 031), added twenty nullable fields to existing rows (032), and added four low-volume streams: score events, a per-pair duel matrix, prone and bipod state edges (033), and grenade throws (034). The convention throughout is that an absent or unusable value lands NULL, never 0, wherever 0 is a real measurement.

0.3.22 (09-18) made SIGTERM flush and exit 0; systemd's stop signal had been killing the daemon inside `can_read` and firing the failure alert on every requested restart. 0.3.23 (09-18) added gap repair: the capture transport loses about 0.1% of markers on the path from the game servers, so when a sequence gap opens the daemon asks the producer, over the rcon session it already holds, to re-log the missing sequences. A resent line is admitted only while its sequence is still missing, so a late original and its resend never double-insert.

### The Match-Report Pipeline

Migration 026 (09-06) gave match reports a home in the stats database: `ktp_match_reports` and `ktp_web_season_aggregates`, both append-only revision stores. The generator lives in KTPInfrastructure (`report_service.py`, added the same day): on a timer it turns finished matches into report rows, rolls them into season aggregates, and `report_sync.py` pushes the publishable ones to the league website, which never recomputes scoring. A report carries a schema version and a quality status, and only a report that passes every hard quality check is marked publishable. The pipeline was installed on the data server for Season 10 under its own service account with SELECT on the tables it reads and INSERT on the two it owns, and a grant-derivation check keeps that list in step with the code. The damage-NULL change in 0.3.13 and the roster, half and provenance columns added through the autumn exist largely so these reports can tell a measured zero from a missing measurement.

### HLStatsX: Schema 25, Schema 26, and Capability Gating

Late September settled how the contract grows. A new schema ordinal has to be whitelisted in the daemon before any producer sends it, because a refused manifest drops every gated stream for the half; schema 25 (09-28, KTPAMXX 1.26.0, which dropped two shot fields) needed exactly that one-line acceptance, and gave score rows the half clock (migration 039). The movement census (`ktp_move_census`, migration 038, applied 09-26, producer active from the 09-28 nightly) was the first stream gated on a capability name instead of an ordinal, so a producer running ahead of its daemon costs one stream and not the half. A round-freeze change (09-29) let flag-state and damage rows whose producer context validates keep their match during freeze time, where receipt-time tagging had dropped them.

Schema 26 (merged 10-04, migrations 040 and 041 applied the same day, daemon restarted 10-05) added the hitgroup and a per-shot lag-compensation rewind group to the shot row and recorded the `sv_maxunlag` in force on the manifest. `ktp_flag_captures` gained a `provenance` column with a backfill of the captures that predate the table, marked `inferred` so they cannot be read as measured.

### Restart Hardening (08-31 → 09-15)

The nightly restart strips the per-minute LinuxGSM monitor cron for its duration and restores it from a backup on an EXIT trap. An EXIT trap does not fire on power loss, and the backup lived in `/tmp`, so a reboot inside that roughly ninety-second window would have left the crontab stripped with its only backup gone: instances down and the mechanism that restarts them deleted, with nothing to alert. The backup moved to a persistent state directory and restores itself on the next run (09-02); `ktp-fleet-health.sh` gained an alert for a monitor cron that is not armed (09-03), then a grace window so it does not fire on the restart it is measuring (09-15). The restart also began sweeping both log trees of every instance for the KTPAMXXCurl stale-socket-map message, with a per-tree positive control so "no hits" and "did not read any logs" are different results (09-10). The tier-2 runner service was made to survive a reboot (08-31), and the kernel-reboot scheduler was changed to judge idleness on play rather than on recording, since the HLTV proxies record continuously.

### The Wave Ledger: The Row Flip Becomes a Gate (09-03 → 09-14)

The version-bump checklist put the fleet version table's row flip *after* the 03:00 activation, so it depended on someone coming back the next morning, and nothing failed when they did not. One early-September wave left two rows stale at once; both artifacts were correct and only the record was wrong, while the table read as authoritative. `scripts/ktp-wave-ledger.py` (09-03) turned the reminder into a gate: `stage-wave.py` records each artifact's md5 at stage time, when it is already known from `--expect`, and refuses to stage the *next* wave while an earlier one has activated and its row still names the build it replaced. The gate sits on the action the operator was going to take anyway, and flipping the row is what clears it. `--base` (09-10) records the source commit each artifact was built from in the same entry, because stage time is the last moment that fact is known for artifacts that do not rebuild byte-for-byte.

Eleven days later the unit of reconciliation changed from the wave to the restart (09-14). The nightly swap activates every staged `.new`, including ones no wave recorded, and a restart had activated two plugins with one in the ledger. `reconcile` and the read-only `sweep` now read every pinned artifact and every staged `.new` on every instance and name what they find: a live build no wave staged, a row whose build is on no instance, a partial activation, a staged file in no pending wave.

### FastDL on a Hostname over HTTPS (fleet 09-09)

`sv_downloadurl` was moved fleet-wide from a literal address over HTTP to a DNS name over HTTPS, uniform on all 24 instances since the 2026-09-09 rollout. The GoldSrc client follows the HTTPS URL, and moving FastDL to another host is now a DNS change rather than a config push to every instance. `docs/MAP_DEPLOY.md` (09-15) records the canonical asset path and the checks. The FastDL index generator also gained a player lookup page over the public demo archive (09-14), a browsable list of texture WADs (09-15) and, in October, a single archive of the current map pool's overviews.

### A Deploy Manifest for Installed Scripts (09-11 → 09-29)

Nothing recorded which commit an installed script came from. A sweep of the data server and game hosts found copies that matched no commit at all, including one whose only difference was a character re-encoded in transit, and live scripts with no source in any repository. `scripts/ktp-install` (09-11) installs a file as the exact git blob and appends a row to an append-only manifest, so a file's md5 identifies its commit. Five scripts that had existed only on the hosts were committed byte-identical (09-13), and `deploy-restart-script.py` began refusing to ship a restart script that had drifted from its tracked example (09-14).

`ktp-install --report` initially answered "untouched since install", which reads identically to "current" and is a different question: on 09-28 it called the tier-2 drift checker healthy while the installed copy was eight weeks and two merged changes behind. `--against-ref` (09-28) compares installed bytes to what a ref holds, `--record-only` (09-29) records a file that is already correct after hashing it against the blob, and a timer runs the freshness report. In October the gate was made to check its own baseline, after it was found reporting a healthy estate because the remote-tracking ref it compared against had itself gone stale, and `--plan` was added to emit the install steps a stale report implies.

### CI: `preprod` Retired Here, Changelog Fragments, Compile Failures That Passed (09-08 → 09-19)

- **A plugin that failed to compile produced a successful build (09-10).** The plugin image ran the compiler under `|| echo WARNING`, which also neutralised `set -e`, so a failed compile yielded a green image that simply lacked the `.amxx`. A server that loads no stats plugin collects nothing, silently. The build now fails, the shipped plugin set is verified against the manifest that loads it, and the shared smoke gate was scoped to the change under test after it failed an external contributor's build over a plugin they had never touched.
- **`preprod` was retired on this repository (09-19).** Tier 2 and the corpus replay had been moved to run on `main` (09-08); an auto-reconciler was tried and removed, and the harness now always comes from `main`. Whether a component repo keeps an integration branch is derived per repo rather than asserted in a document.
- **Changelog fragments (09-15).** Every open PR conflicted on the `[Unreleased]` heading, so entries moved to one file per change under `changelog.d/`, assembled by `scripts/assemble_changelog.py`.
- **A workstream check on pull requests (09-16).** Each PR declares the workstream it belongs to and a reusable workflow checks that declaration against a shared coordination record; a documented break-glass path followed (10-05).
- **The weekly fleet audit became a workflow (09-10).** The root cron ran from a checkout that by design never pulled, so a check merged to `main` was not a check that ran. The workflow checks out the reviewed commit on every run. The job holding fleet credentials runs no model and the triage job that runs a model holds no credentials. Because the repository is public, the collected text is redacted by shape before anything is published (09-14).

### Alert Routing and a Health Check That Can Say It Died (09-11 → 09-21)

A mid-September survey found sixteen alert producers carrying five colour palettes and their own channel defaults, with one channel absorbing crash, health, perf and digest traffic. `ktp_alert_routing.py` and its shell twin (09-15) became the single place that decides an alert's channel, glyph and colour, documented in `docs/runbooks/ALERT_ROUTING.md`, with `ALERT_COVERAGE.md` as the companion that lists what is watched and what is not.

The data-server health check received most of the month's fixes. Disk alerts gained a deadband so a value sitting on a threshold cannot oscillate; the check began watching every live timer rather than three; and a fault is now aged from when it broke rather than from when it was noticed (09-21). The largest change was 09-17: the check had been dying partway through for fifteen days, and an aborted run and a healthy estate produce the same output. It now writes a run ledger from an EXIT trap, with the line number of an errexit death, so its own silence is detectable.

HLTV monitoring got the same treatment. A proxy came up after a scheduled restart without its per-instance config and answered "not connected" for most of a day while its port was bound and its unit active; `ktp-hltv-liveness.sh` now checks that each bound proxy is actually recording (09-11). The demo renamer stopped dropping cancelled and force-reset halves, which never send a window-close event (09-11), and `check-hltv-api-drift.py` compares the running HLTV control API against its tracked example with secrets normalised by shape on both sides (09-15). `ktp-timezone-drift.py` (09-09) pins an assumption nothing had enforced: the stats daemon interprets game-log timestamps in its own timezone, so a host provisioned in UTC would misattribute events.

On the game hosts, GRUB was pinned to rank lowlatency kernels by flavour instead of by menu position after a generic kernel published ahead of its lowlatency twin became the default entry (09-13), and `ktp-fleet-health.sh` began watching each host's disks (09-18).

### The Script Freshness Guard (09-21, extended 10-03 and 11-09)

A local checkout falls behind and nothing says so. Run from it, an old `stage-wave.py` parses its arguments, stages to 24 instances, verifies the md5s and prints a clean result, and every gate added since simply does not run. No flag is rejected, because a copy that lacks a flag never sees one. On the checkout where this was found the stale stager was missing `--pull-live`, `--base`, the row-flip gate and the ledger write. The standing remedy had been a sentence in a document telling the operator to run the current version, which is a rule applied from memory and therefore applied sometimes.

`scripts/ktp_script_freshness.py` (09-21) replaced the sentence with a refusal. Each fleet-writing script calls `require_current()`, which asks git whether the executing file and the siblings it loads differ from `origin/main`, fetching at run time to settle the ref. It fails closed: drift, no checkout, a path missing from the ref, a failed git call and a failed fetch on an otherwise clean copy all refuse with exit 3, because "could not tell" and "fine" must not produce the same outcome.

Two extensions followed from running it. An installed copy in a system path is in no checkout, so the nightly soak's verify step would have refused every night; from 10-03 such a copy is checked through its deploy-manifest row instead (unchanged since install, and those bytes are a committed version of the source path). On 11-09 that second leg was relaxed from "the tip blob" to "some committed version within a bounded history window": a merge that touched the source file had made the installed copy stale, the guard refused, and the soak reached no verdict at all. A copy that is behind now runs and is named as behind on stderr; a copy that was edited still refuses.

### Distributor Drift: Comparing the Deploy Tree to the Fleet (09-28 → 10-30)

KTPFileDistributor is event-driven and never reconciles, so a config changed directly on the instances survives until someone next touches that file at the source, and is then silently overwritten everywhere. That had happened three times; the costliest pushed a months-old `discord.ini` with one value changed and removed a channel key, which stopped match-start embeds on a path that only competitive play reaches. `audit-distribute-drift.py` (09-28) compares the distribution tree to what the instances hold at file level, and `audit-config-key-drift.py` (10-01) names any config *key* present on the fleet that is in no source file. Sectioned INI files were added with section-qualified keys on 10-30. Write attribution for the distribution tree (an auditd rule, 08-26) records who changed a file there.

### Match Reports, KTPR v2 and the Weekly Rating Ladder (09-06 → 09-30)

The largest body of new code in the repository this season is the analytics pipeline under `scripts/`. `report_service.py` generates a per-match report from the stats database once every half has closed, `report_sync.py` publishes it to the league website, and a timer-driven unit runs the pair; the public shape is a versioned DTO contract (`docs/ANALYTICS_REPORT_DTO_CONTRACT.md`). A match-type rule was added before the first production run, which would otherwise have published practice matches as league data, alongside a post-run verifier that can fail (09-10); 12-mans are built as shadow reports that are never published (09-23).

- **KTPR v2 (shadow from 09-06).** The rating gained a flag-swing component: every flag change or kill is priced as the change it makes to the probability of winning the half, from a baseline over flag control and man advantage. Spawn ownership is read from the maps rather than inferred from play (09-10), and the first per-map coefficient table shipped 09-28, with a weekly refit that proposes a patch for the operator to accept.
- **The weekly ladder (09-10).** `scripts/mmr/` and the `mmr-weekly.yml` job maintain a player rating ladder from match results: confidence is damped until there is evidence, only players who actually played are rated, and a methodology payload publishes week-by-week accuracy and log-loss so the model's convergence is visible (09-25). Divisions never play each other, so the cross-division gap was measured on mixed-division 12-mans and wired in as a prior (09-30).
- **Report blocks.** Kill streaks and per-side splits (09-14), progression (09-17), and a "plays" block (09-19) that groups a player's kills, deaths and captures into valued plays.
- **Caster alignment (09-26).** `caster_align.py` lines up a cast transcript against a match's priced events, used to check that what the model prices is what commentators call out.

### Season 10 Goes Live

Thirteen season-critical rulings were written into the rule text on 09-04 and enacted by admin vote on 09-08, covering which server a map is played on, roster drops, transfers and swaps, and when a forfeit is charged. The client cvar list was corrected against what the fleet enforces (interpolation floor and ceiling, view-bob ceiling, an `fps_max` recommendation of 100.5, and five settings removed because Day of Defeat does not have them; 09-08 to 09-13).

On the site, the schedule and team pages were gated on the season's publication state rather than on rows existing (09-03, after a schedule was visible before publish), and Season 10 was published in early September. Match reports generated by the game servers arrived on the site from 09-08: per-match report pages, season aggregates, and player pages built from them, with a redesigned public match report on 09-14.

### Anti-Cheat (High Level)

The 0.8.x line opened: 0.8.0 (09-01), 0.8.1 (09-04, signed-update enforcement), 0.8.2 (09-06, live 09-07). Anti-cheat review moved onto the league site: admin review pages merged 09-15 and verdict recording from those pages on 09-26, so reviewers work under the site's own admin roles. On 09-26 the site also gained first-login binding, where a player verified on the league site authorises their own first sign-in in the client. Detection specifics stay out of public docs by policy.

### KTPDoDServerConfig: A Home for the Server Config

The KTP-authored server configuration (config templates, map list, mapcycle, per-map configs) was imported into its own private repo on 09-11 and made the canonical copy, with the public `.example` files in KTPInfrastructure marked as possibly lagging. From early October its CI checks the plugin load list against what the fleet loads.

---

## October 2026 - Per-Shot Evidence

**Focus: answering questions per shot and per player instead of per ten-second aggregate. The engine published the rewind each shot was judged against through a named API that needs no version bump, DODX stamped it onto the shot row, and the long-deferred lag-compensation ceiling question was settled from fleet-wide data: the ceiling stayed where it was. Per-client network slices put a player's own frame pacing and packet timing on record, and the same data reached the match page. A run of fixes dealt with extension mode quietly not doing things: per-map configs that ran once per process, message hooks that were never dispatched, a go-live signal that had never fired.**

### KTP-ReHLDS: per-shot rewind record as a named plugin API, `ktp_rewind_v1` (merged 2026-10-04; build 1065, fleet 2026-10-17)

The `rewind:` and `net:` lines are 10-second aggregates behind profiling. They cannot say how many individual shots a different `sv_maxunlag` would have served. `SV_SetupMove` now writes one current-rewind record on every exit (owner slot, flags, the depth it rewound and the depth it wanted before the clamp) and `SV_RestoreMove` closes it. Every usercmd in a packet runs between the two, so a module reading the record from a command's PreThink reads the rewind that command's traces ran against. The flags say whether a rewind was attempted, whether the history reached the target time, whether the ceiling clamped it, and whether the estimator was on.

It is exposed through `Rehlds_RegisterPluginApi("ktp_rewind_v1", ...)` in a new header, not through `rehlds_api.h`: no vtable slot and no API version bump, so engine and KTPAMXX can deploy in either order and a module on an older engine reads NULL. A layout change is a new name, never an edit. DODX consumes it to stamp each logged shot (the stats schema-26 work). With per-shot records flowing fleet-wide from 10-17, the deferred ceiling question was settled in late October: `sv_maxunlag` stayed at 0.3 s.

### KTP-ReHLDS: `Con_DebugLog` made safe for background threads (merged 2026-10-12; build 1065, fleet 2026-10-17)

The Steam background thread's send loop calls `NET_SendPacket`, whose failure path prints through `Con_Printf` on a dedicated server. With `-condebug` set, that reached `Con_DebugLog`: a static format buffer two threads could interleave into, a cached file handle whose reopen branch could close a handle another thread was writing through, and the engine filesystem layer, which is not safe against main-thread map loads. The `.931` thread-identity gate could not close it, because the off-thread line reaches that branch precisely when the capture is gated. The write was kept and made safe: the buffer moved to the stack, the handle is opened once on the game thread and published atomically, and it is never reopened. An off-thread print before the handle exists is refused and counted on a new `condbg_drops=` field on the `io:` line, as is a failed open or write.

The rule that the Steam thread must not reach the console had been a source comment since `.913` and was violated 34 lines below it. A CI job now checks the invariants structurally and runs a self-test that mutates the real sources and asserts each mutation is rejected.

### KTP-ReHLDS: per-client `net_client:` slices and `ktp_net_flush` (builds 1069 to 1076, fleet 2026-10-21 to 2026-10-31)

A player's command-rate change that turned "very jittery" into "fine" moved nothing the server recorded, because what changed was client frame pacing and per-command duration was stored nowhere. The engine gained a per-client accumulator closed on demand by a new server command, `ktp_net_flush [match] [half]`, which prints one `net_client:` line per connected human and restarts every slot. A match plugin issues it at match start, at half end and periodically during a live half. Each slice carries a histogram of `usercmd.msec` (the client's own frame time, measured server-side), a move-packet arrival-gap histogram, packet and command counts, and `stale_delta`, a count of deltas built from an acknowledgement older than the frame ring.

Three corrections followed from the first live matches. The half-end flush runs after the level change has inactivated every client, and the emit printed only active clients while resetting all of them, so each half's slice was discarded; it now gates on connected (fleet 10-26). A disconnect lost the slice it interrupted, so the departing client's line is now printed from the drop path with `end=disconnect reason=<string>` (fleet 10-27). The longest arrival gap was the last bin of a 256-bin histogram and saturated at 255 ms; it became an exact value with a `stalls=` count of gaps of 250 ms or more (fleet 10-31).

### KTP-ReHLDS: ack-gap fields, `ktp_rewind_shift_v1`, and the pusher clock quantizer (merged 2026-10-30; build 1094, fleet 2026-11-05)

`net_client:` gained `ack_p50/p95/p99`, `ack_max` and `ack_late`: the time between a client acknowledging successive server updates. Arrival gaps measure the upload path; a steady arrival gap beside a long ack gap means updates stopped reaching the client, which is the stutter a player sees. A second named plugin API, `ktp_rewind_shift_v1`, returns how far the open rewind moved a given target from its true origin, so a consumer can stamp it when a trace hits a player. It got its own header and name so the frozen `ktp_rewind_v1` layout was not edited.

The first door fix addressed clock arithmetic. A pusher's `ltime` is a float that `SV_PushMove` / `SV_PushRotate` advance by `movetime`, while the push distance comes from the unrounded `movetime`. Past a few hundred seconds the clock cannot represent the sum, and because every step is the same size the loss is a fixed ratio and not noise. A door then reaches its think time off the planned angle and the game DLL snaps it to the final angle without pushing anyone. At 1 ms frames a 90 degree swing of a 100 deg/s door ended about two degrees out; at 10 ms frames the error stays under a tenth of a degree, which is why this is a high-frame-rate problem. `ktp_pusher_clock_quantize 1` quantizes `movetime` to what the clock can hold before either push call (default `0`, the previous path byte-for-byte). The obvious two-line form compiles to nothing on this 32-bit x87 build; the `volatile` store in `KTP_PusherClockStep` is the mechanism.

The Linux CI build also needed `CMAKE_POLICY_VERSION_MINIMUM` once the hosted runner moved to CMake 4.

### Commit-sweep guard and contribution rules (2026-10-05 to 10-09)

The main checkout is shared by concurrent sessions, so a bare `git commit` took whatever anyone else had staged. `.githooks/pre-commit` now refuses a bare commit and `commit -a` in the main checkout when anything is staged, and allows the pathspec form; linked worktrees have their own index and skip the check. `CONTRIBUTING.md` was added the same week.

### `amxxpc`: compiled plugins no longer carry uninitialised heap (merged 2026-10-09, test 2026-10-17)

`ReadFileIntoPl()` sized the plugin image as the AMX header size plus the debug header size, allocated it with `new char[size]` and read the `.amx` into it. The debug header overstates what the compiler wrote, so the read came up short and the unread tail of the buffer shipped into the `.amxx` as raw heap. A small plugin therefore built to a different checksum, and sometimes a different size, on every run even with the commit and build time pinned. Large plugins were unaffected only because their allocation was served by fresh zeroed pages. The buffer is now zero-initialised (`new char[size]()`). The change is format-neutral: no header field moved, and the runtime walks the debug tables by their counts and never read the tail. The upstream sizing error in `append_dbginfo()` was left alone because correcting it would change every artifact's bytes.

A source-contract test (`scripts/test_amxxpc_image_zeroinit.py`) locks the one-character fix. A build-twice-and-compare test was rejected as the gate after it was shown to pass on the broken tree: the tail only varies when the heap it comes from varies.

### Per-map configs run on every map in extension mode (merged 2026-10-13, fleet 2026-11-11)

`CoreConfig`'s latches are reset by `CoreCfg.Clear()`, called from `C_ServerDeactivate_Post`, which is a Metamod-only path. Extension mode's map-change path never cleared them, so `m_ConfigsExecuted` stayed set after a process's first map: `configs/maps/<map>.cfg` was executed once per process and `OnConfigsExecuted` stopped firing. `KTPAMX_ReloadPlugins()` now clears `CoreCfg` with the other per-map state and re-arms the config timer after `plugin_cfg`. The defect was confirmed from the fleet's own logs before the fix: across fourteen sessions of the two maps that have a per-map config, none of the cvars those files set changed. One divergence was left in place deliberately: `amxx.cfg` still executes once per process in extension mode.

Both this fix and the `register_message` refusal reached the fleet in the core build that swapped in on 2026-11-11.

### Schema 26: Hitgroup and the Per-Shot Rewind Record (fleet 10-14)

`dodx_get_shot_target3` added the hitgroup to the target record, and `dodx_get_shot_rewind` exposed, for each shot's usercmd, the lag-compensation record the engine publishes through a named API: flags, the rewind depth applied and the depth wanted before the ceiling. DODX resolves that API at attach and stamps the record in its PreThink hook body, inside the packet's lag-compensation window, so the record belongs to the usercmd whose traces ran against it and exists for misses as well as hits. On an engine without the API the fields read -1 and nothing else changes, so no API version bump was needed.

The daemon side shipped first, then DODX and **stats_logging 1.27.2** together at the 10-14 restart.

1.27.1 and 1.27.2 fixed two boundary defects on the way: the move census window closed on its own timer and not on the half, so the first row of every half carried warmup, and control-point reads at a map boundary raised a native error that aborted the forward, because DODX clears its control-point array at changelevel while the plugin still held the old map's count.

### Shots That Hit Nobody (fleet 10-22 to 11-05)

Every diagnostic field on the shot row was stamped from inside the branch that requires the trace to have hit a player, so a shot that resolved against the world left no record at all. `dodx_get_shot_traces` (10-16) made the usercmd's trace count readable on that path and `dodx_get_shot_miss` (10-20) stashes the ray of the first shooter-owned trace, whatever it hit. Both reached the fleet in the 10-22 DODX build. Nothing called them until **stats_logging 1.37.0** (fleet 11-05) added a `shot_miss` stream beside the shot row.

**1.34.0** (10-30, fleet 11-05) added `tgt_shift` through `dodx_get_shot_target4` and a second named engine API: how far the shooter's rewind had moved the victim from where the victim really was when the shot was judged, in world units. It is the "shot behind the wall" a victim feels, measured per hit.

### Player Actions: Voice Commands, Hand Signals, Own-Weapon Kills

A lighter thread ran through late October. **1.28.0** began counting voice commands as generic player actions and **1.32.0** added hand signals. **1.32.1** stopped logging the commands that merely open a voice menu, and **1.33.0** (fleet 10-27) resolved menu picks to the voice they play, kept apart from bound keys: most players use the menu, and a menu pick arrives as a bare slot number. **1.35.0** added a hidden statistic for a player killed with the gun they dropped. **1.36.0** replaced prefix matching with an allowlist of the codes the daemon actually resolves, after a player's invented bind turned up as an unresolvable action; a deny-list admits by default, so any new command would have arrived pre-approved.

### KTPMatchHandler 0.10.178 → 0.10.180: Chat Words That Were Commands

- **The bare word `cancel` is no longer a match command (0.10.178, 10-16; fleet 10-23).** A player typing `cancel` in chat cancelled a 12-man; the players restarted with the wrong command and the match was recorded as a league fixture. `.cancel` and `/cancel` are unchanged. Bare aliases remain only for read-only commands, where a stray chat line costs nothing.
- **Pre-match HUDs stopped being recorded into HLTV demos (0.10.179, fleet 10-23).** `ShowSyncHudMsg(0, ...)` sends to every client and the HLTV proxy is a client, so the lobby text was baked into every demo. The pre-start, ready-up and second-half/OT pending HUDs now go to connected humans only. The pause HUD still broadcasts on purpose: the caster overlay feed carries no pause countdown, so suppressing it would take information off the broadcast that nothing else supplies.
- **A chat command can no longer become a 1.3 Community Queue ID (0.10.180, fleet 10-29).** While the 12-man captain is entering the Queue ID every chat line is captured and the sanitizer strips the leading dot. A captain answered the confirm prompt with `.confirm` twice, the match ran under a queue id of `confirm`, and the stats daemon found no matching interval and refused every capture line of the match. Input starting with `.` or `/` is now refused. 0.10.184 (fleet 11-12) extended the refusal to every bare command word the plugin registers, with a test that derives the list from the source.

### KTPCvarChecker 7.43 → 7.45: Client Settings on the Same Clock as the Engine's Numbers

The plugin had queried `cl_updaterate`, `cl_cmdrate`, `rate`, `ex_interp` and `fps_max` every few seconds for months and kept nothing but violations. **7.43 (fleet 10-24)** writes a `NETOBS_SNAPSHOT` log line per player carrying all five plus the lag-compensation flags: when the set is first complete, on every later change, and at match start, half end and match end, taken from the match handler's forwards. The same boundaries issue the engine's `ktp_net_flush <match> <half>` command, so the engine's per-client network slice and the client's declared settings share a half label. **7.44** flushed every 60 seconds while a half is live, because one row per player per half could not be read against a complaint typed at a particular minute. **7.45 (fleet 10-26)** shortened that to 10 seconds, matching the engine's own server-wide window. All log-only; nothing new is enforced.

### CI: `preprod` Retired, Selftests Enumerated

The `preprod` integration branch introduced in August was retired on 2026-10-05 (tip preserved as a tag) and `main` became the only base again; the Lane B component refs that had ridden other repos' `preprod` moved to `main` in the same change. Before that, the harness reference had been pinned to a commit instead of a moving branch (08-30), a check was added that a Lane B call never mixes lineages across the three repositories it assembles, and from 09-19 the harness is taken from KTPInfrastructure `main`. A migration added here must be registered there first, or Lane B fails every PR with a named error instead of silently skipping it.

The daemon's own gate is a list. `corpus-regression.yml` enumerates each `selftest-*.pl`, and each one lifts the shipped sub out of `hlstats.pl` between markers so a revert fails the test. A selftest that is committed and not listed never runs, and one test exists only to assert that nothing assigns at file scope below the daemon's main loop, where it would never execute. Migration contracts (clean apply, rerun, index repair, fail-closed on an incompatible table) run against the same production-parity MySQL image Lane B uses. The corpus replay itself checks parsing of committed logs and compares a short list of fields, which the repo's notes now say plainly.

### HLStatsX: Rejection Reasons, Refusals, and Action Families

October's daemon work was about refusing visibly. The frag-context join stopped depending on when the daemon read the marker for kills outside a match (10-06). A map name is refused where it is derived instead of after it is written (10-07). The flag-state writer had warned about an unprovable producer context and then stored the row anyway from daemon memory; it now returns (10-09). And a refused capture marker records why: `ktp_capture_health.rejection_reasons` (migration 044, daemon live 10-13) tallies a normalised reason per stream, bounded in length and distinct count, where most rejections had previously arrived with every reason column at zero. A time-ordered index on position samples (migration 043, 10-06) removed a whole-half scan from the shot-placement join.

A run of seed-only migrations (045 to 049 and 051, 10-19 to 10-30) registered voice commands, hand signals, voice-menu picks and `own_weapon_kill` as actions for matching `stats_logging` releases, with no daemon code. They surfaced a reload defect: SIGHUP rebuilt the action cache but left the unresolved-action tally the ingest monitor alerts on, so a correct seed plus the documented reload could not clear the alert (fixed 10-26). The move census gained three optional histograms (046, 047), and an empty optional field stopped dropping the whole row (10-24). Shot rows gained `tgt_shift` on 10-30 (migration 050): how far the shooter's rewind had moved the victim when the shot was judged.

### HLTV: Drift Check on a Schedule, Retention Retuned

The deployed `hltv-api.py` holds a live key and cannot be committed, so nothing had compared it with the tracked example. `check-hltv-api-drift.py` (09-15) normalises secret-shaped assignments on both sides and diffs. It became a standing check on 10-14, with a wrapper that maps exit codes to alerts and never forwards the checker's output. The HLTV liveness alert path was bounded on 10-09 so that an undelivered page is itself visible. On 11-10 demo retention was retuned: official match demos are kept, and 12-man and scrim demos age out after 30 days.

### Shared Staging and the Match-Day Rule (10-03 → 10-09)

`stage-wave.py` had been written for one operator on one workstation: a per-home ledger, version rows beside that checkout, and nothing serialising two people staging at once. `scripts/ktp-deploy.py` (10-03) wraps it for shared use: an exclusive lock held for the whole run, a shared checkout re-proved at `origin/main` each time, one ledger and one rollback directory, and the deployer's name recorded on every entry. Wave ids are claimed atomically so two stagers cannot collide. The host-side install was documented as a proposal in `docs/runbooks/SHARED_STAGE_WAVE.md`.

On 10-09 the staging tool learned the calendar. A staged `.new` swaps in at the next 03:00 ET, so the rule is judged by the day a wave *activates*: a wave staged on a Saturday night would go live on Sunday morning, the league's match day. `stage-wave.py` refuses that unless the operator passes `--emergency "<reason>"`, and the reason is written into the ledger.

### Run Records, the Monitor Guard and Platform Upkeep (10-03 → 10-14)

- **The LinuxGSM monitor no longer restarts into a network outage (10-03).** A game host lost carrier for about four minutes; the per-minute monitor saw failed queries and restarted every instance into a network it could not bind, producing a core each, then restarted them all again when the link returned. `monitoring/monitor-guard/ktp-monitor-guard.sh` wraps the monitor line and skips the tick when the instance's bind address is not assigned, its interface has no carrier, or there is no default route; a hung server on a healthy host is restarted exactly as before.
- **The crash reporter stopped keeping a private copy of the relay secret (10-06).** When the secret rotated into the shared relay config, the reporter's own copy was left behind on every game host: cores were captured and backtraces written, and no alert was ever posted. It now reads the shared file at run time. A later note (10-23) records that re-processing a core regenerates its backtrace against whatever engine binary is on disk at that moment.
- **Scheduled units keep their findings (10-07).** Several oneshot units report by printing and exiting non-zero, and the journal held about two days, so a weekly unit's output could be gone before anyone read it. `ktp-run-record.sh` and `docs/runbooks/UNIT_RUN_RECORDS.md` settle one convention, a dated file per run under the unit's state directory, and the journal cap was raised with its drop-in now tracked (10-05).
- **Line endings (10-12).** `.gitattributes` pins were added for file classes no rule reached, and thirteen files that were CRLF on `main` were renormalised; a pin alone does not convert a blob.
- **Housekeeping guards.** `check-pr-required-contexts.py` (10-10) compares a PR's required checks against what actually reported for its head commit, because a missing required check and a failing one render identically. A pre-commit hook (10-05) refuses a bare `git commit` in a shared checkout, where it would sweep up someone else's staged work. `check-live-script-inventory.py` (10-08) validates the inventory of installed scripts.

### Weekly Outliers and Connection Data in Match Reports (10-05 → 10-25)

A question that took a day of hand queries to answer (was a player's bad half the server or the player?) became a standing report. `weekly_outliers.py` (10-05) ranks every official player-half against that player's own history on a fixed set of rates, and the same data moved onto the match page: from 10-11 every report carries a `connection` block with each player's share of intervals as the server's worst client for jitter, latency or drops, later split into ten-second slices and per-minute rows (10-23, 10-24). Two smaller nightly reports followed from the new voice-command and weapon-pickup capture: voice-command usage (10-23) and kills made with the victim's own dropped weapon (10-31). Every published stat now declares its definition and unit in a glossary inside the DTO (10-03), and a pull request that changes analytics output must either bump the schema version or state that stored values do not change (10-12), after two fixes left published reports on pre-fix values with nothing to revisit them.

The weekly map-coefficient refit reached the end of a run for the first time on 10-15 and its proposal was accepted; the refit now runs in an isolated worktree under a sandboxed unit.

### `ktp-nettest`: A Per-Region Connection Test Node (10-25 → 11-24)

`services/ktp-nettest/` (10-25) is the node behind a "test my connection" feature on the league website: a self-hosted test per region, because a generic speed test measures the route to someone else's servers. Its first measurement is a stall test, sixty seconds of small packets over an unordered, no-retransmit WebRTC data channel echoed by the node, which shows the short gaps that a TCP speed test retransmits away. Runs require a short-lived signed ticket minted by the website for a signed-in player, and the node refuses to run at all while a match is live on its host, reading the local game logs to decide; unreadable logs count as busy. In November the client was moved into a sandboxed frame served from the node's own origin so a wrong node URL cannot run script with the site's privileges (11-14), a deploy kit and a refusal to start on a placeholder secret were added (11-16), and the stall test was moved onto a dedicated worker timer after browsers' throttling of hidden-frame timers made every real run report one stall per second (11-16).

### Site and Ruleset, Mid-Season

KTPAntiCheat 0.8.3 was cut 10-01. The site added an admin view of per-match anti-cheat compliance (10-09) links from a fixture to its HLTV demos (10-06), and a "Test my connection" page (site half merged 10-26; its regional test nodes, which live in this repo, were not yet hosted at the time of writing). The ruleset's §5.6 was corrected on 10-22: it had said screenshots are not uploaded, when they are required with the score report.

---

## November 2026 - Doors, Playoffs and Provenance

*Covers through 2026-11-28.*

**Focus: two months of door reports ended in an explanation. At a thousand frames a second a rotating door moves in slivers and fights a blocker every frame, and under that sat a game-DLL rule that can send a blocked door back into the player; the engine gained fixed-rate door stepping and, behind a default-off cvar, a guard for the reversal. Builds learned to refuse when they could not say what they were built from. The CI runners on the data server were split by privilege. Season 10 went to playoffs on the league site, whose admin area gained an audit trail.**

### KTP-ReHLDS: command-rate average guard read the wrong cvar (merged 2026-11-03; build 1094, fleet 2026-11-05)

Both ReHLDS command-rate limiters decided whether their *average* check was switched off by reading the *burst* cvar. Setting `sv_rehlds_movecmdrate_max_avg 0` to disable the average limiter left it armed and comparing every client against zero, which would kick or auto-ban every active client at the next half-second tick. Setting the burst cvar to `0` silently disabled both checks. Each guard now reads the cvar whose threshold it enforces. Nothing changes while both are positive, which is how the fleet is configured.

The same day two player reports were closed as negative findings from the new per-client data: a multi-second client-side stall is common at full server frame rate, a flood kick observed after one was a consequence of the stall (the limiter is handed the sequence gap) and not evidence of a flood, and a claim that one region was worse than the rest did not survive normalizing by play volume.

### KTP-ReHLDS: version stamp refuses a build with no usable git history (merged 2026-11-04 and 2026-11-05)

Every git call in `appversion.sh` had a silent fallback. A build that could not read its history wrote `APP_VERSION "3.22.0.0-dev"` with an empty commit SHA, exited 0 and printed the success banner. The case that exposed it was a Windows git worktree built through WSL: a worktree's `.git` is a file holding a Windows path, which git inside WSL reads as relative. The binary was functionally correct and recorded nothing about what it was built from, and because deployments are identified by checksum, every identity check passed it. The only tell was the zero build number.

`check_git_provenance()` now fails the version step before anything compiles when `HEAD` cannot be resolved or the commit count is unusable, and prints git's own error. A shallow clone was the second hole: `git rev-list --count` answers 1 in a `--depth=1` clone, which stamps a wrong but plausible number, so the gate also rejects a shallow repository and requires a count above 1. The Windows `appversion.bat` got the same refusal. `REHLDS_ALLOW_NO_GIT=1` is the deliberate escape for a source tarball; it stamps `-nogit` so the artifact says what it is. The documented build procedure became a full clone on a native Linux filesystem.

### KTP-ReHLDS: containment probe for doors (merged 2026-11-03 and 2026-11-08; builds 1094 and 1103, fleet 2026-11-05 and 2026-11-09)

The `push:` counter sees blocked pushes, and a block does not leave anyone inside a door: the engine puts both parties back. The stuck reports described the other case, a door that finishes its swing with a player inside it and nothing logged. `ktp_pusher_contain_report 1` samples the stopping edge: when a moving pusher parks, each connected client's hull is clipped against that pusher alone, and a start-solid result is a containment. It is report-only and uses a clip call that does not overwrite the global trace the game DLL reads. The `contain:` record prints whether the probe is armed and how many pushers stopped, so a zero is readable. A second pass counted by episode, since one player standing in a doorway inflated the hit count for as long as the door kept being nudged, and added a `contain_episode:` line naming each door by map, classname and targetname copied at the time of the hit.

### KTP-ReHLDS: fixed-rate door stepping, `ktp_pusher_step_hz` (merged 2026-11-10; build 1110, fleet 2026-11-10)

Doors advance by `host_frametime` every server frame. On a 1 ms frame a 100 deg/s door moves in 0.1 degree slivers, and a blocked door reverses by one sliver per frame, so a shallow overlap that a single 10 ms reversal used to clear became a per-frame block and reverse fight. With `ktp_pusher_step_hz` set, `SV_Physics_Pusher` banks frame time per pusher and pushes once a whole step has accumulated; at `100` every door steps as it did on a 100 fps server. Player movement, traces, lag compensation and client updates stay on the 1 ms grid, and a door's think still lands on the same time. Default `0` runs the upstream selection unchanged. The same build printed `net_client:` slices with no packets instead of skipping them, because a client that was timing out sent none and left a hole in its rows for the whole stall. This build was activated the same day by a manual restart of an idle fleet, with the cvar set to `100` on every instance.

Stepping changed what `push:` counted: a stepped door blocks once per step, a few frames apart, and each block opened a new episode. Build 1116 (merged 11-14, fleet 11-16) made the episode rule step-aware and added `blocked_ms=`, the door motion lost to blocks in milliseconds, which reads the same at any step rate.

### KTP-ReHLDS: reversal guard for blocked rotating doors (merged 2026-11-18 and 2026-11-22)

With stepping in place, long holds remained on door maps, unchanged by step rate. The reproduction (`design/rotating-door-holds/`) traced them to the game DLL: DoD's `CBaseDoor::Blocked` acts at most once per 0.25 s of server time, and on a blocked close it reopens toward a side chosen from the facing of whoever last opened the door. For about half of all facings that side lies past the blocker, so the door keeps pressing into the player until the opener turns or the blocker leaves.

`ktp_door_reversal_guard` (default `0`) has `SV_PushRotate` note the door's angular velocity and next think before `pfnBlocked` and look again afterwards. If the game re-targeted the door and it still turns the way the blocked step did, the guard re-targets it to the other destination at the game's speed. That requires writing one field of the game DLL's private door data, so the write is bounded twice: the engine hashes the game DLL at load and the guard runs only on the one build the field offset was read from (armed on any other, it logs a refusal and resets the cvar), and before each write the field must equal the value the door's own motion implies. Only `func_door_rotating` entities that rest closed at zero and have no `targetname` are touched. `push:` gained `guard=` and `guard_skip=`. A follow-up made the identity check work under Metamod, used only by the bot test topology, by hashing the game DLL Metamod loaded instead of Metamod itself. Both were merged with the cvar off. Build `3.22.0.1126-dev`, which carries them, was staged to every instance on 11-25 and verified live on all 24 on 11-28, with the guard left at its default; switching it on waits for a bot-driven test on a second door map.

### `.amxx` bytes depend on the include layout (2026-11-10)

Two correctly recorded build bases had failed to reproduce their fielded plugin, which looked like bad provenance. The cause was the debug block, which records each include by the path the compiler opened it under: sources compiled with `-i../include` and the same sources compiled flat beside an `include/` directory produce identical code and data segments and different trailing debug bytes. Two different `amxxpc` builds gave identical output in each layout. The repo documentation now says to try both layouts before treating a mismatched rebuild as evidence, and to compare builds by inflating both payloads.

### `plugin_precache` gated on the map actually loading (merged and fleet 2026-11-23)

In extension mode, `plugin_precache` and the queued `force_unmodified` files are driven from the `PF_precache_model_I` hook: `SV_InactivateClients` re-arms a once-per-map latch at the start of a map change, and the next `precache_model` call was taken to mean the new map had started loading. On 2026-11-22 the game DLL precached a model while clients were still being dropped for an admin changelevel. The hook ran `plugin_precache` and passed the queued files to the engine while the server was still active, and the engine stopped with `Host_Error: PF_ForceUnmodified: ... Precache can only be done in spawn functions`. Production instances crashed mid-changelevel that day and were respawned automatically.

The hook now does its once-per-map work only while `IRehldsServerData::GetState()` reports `ss_loading`, the condition `PF_ForceUnmodified` itself enforces; any other call passes through and leaves the hook armed. The vendored `IRehldsServerData` class gained the missing slots so that it matches the engine slot for slot. The fix was built, staged and swapped in at the next nightly restart. The integration suite does not reproduce teardown-time precache, so the repo documentation carries the log signature and the rule that any new once-per-map work in that hook stays behind the gate.

### Kill Weapon Attribution: Three Attempts (10-21 to fleet 11-16)

The stats daemon joins DODX's frag marker to the engine's stock kill line on the weapon name, so a disagreement between the two shows up as a kill that appears to be missing. DODX's Damage hook named the kill weapon from whatever the attacker held when the victim's health message arrived, which is a usercmd after the kill and can be a weapon the engine never logged: a switch, a respawn into a new class, a butt or bayonet hit.

The first fix (fleet 10-22) covered only the ordering in which the death message arrives first. The second (11-11, fleet 11-13) held a Damage-hook kill until the death message named the engine's weapon. Neither had any effect in production, and the nightly bot match kept showing the same disagreement. The cause was one layer down: DoD sends the death message's weapon as a byte id, and the handler had been reading it as a name string, so it resolved to "no weapon" every time and both fixes fell back to the held weapon. The third fix (11-15, fleet 11-16) reads the byte.

The same cut fixed the source of most of the wrong held weapons. DODX dropped the whole current-weapon message while stats were paused, and the round freeze pauses stats, so a player who respawned into a new class during the freeze kept the previous life's weapon as current until the next message. The in-hand weapon and clip now follow every message, and only the shot count waits for stats to be live.

### Accounting Fixes and Untracked Play (November)

A fleet-wide comparison of `weaponstats` score sums against score events found that about a tenth of scoring player-halves were short. Objective points are credited to the weapon in hand when the score message arrives, and `get_user_wstats` refused to return a row for a weapon with no shots, so a capture made while holding a weapon the player had not fired that half reached no log line. The row is now returned (fleet 11-09).

**1.38.0** (fleet 11-07) emitted the causal links between a frag, its assists and the life they belong to; the daemon and table had been ready and nothing had produced them. **1.39.0** (fleet 11-13) made the move census emit windows outside tracked matches under the explicit untracked sentinel the other streams already use, where it had been discarding them. **1.39.1** (fleet 11-20) fixed a gate that left every untracked stream silent from a server's first match until its nightly restart: the flag allowing untracked events was cleared when a match context closed and set again only by the next match start.

At the end of the period KTP-ReAPI and KTPAMXXCurl were both unchanged on the fleet since August, and DODX and stats_logging had each been through more than a dozen fleet builds.

### KTPMatchHandler 0.10.181 → 0.10.188: Anti-Cheat Readiness at Go-Live, and Boundary Timestamps

- **Go-live anti-cheat roster report (0.10.181, fleet 11-06; reworked in 0.10.182/0.10.183, fleet 11-10).** When a match goes live, the deferred start phase asks the anti-cheat backend which rostered players have a live client session and prints the result in chat. A failed call says so once in chat, so silence is never read as an answer. The public lines name who is live, never who is not. Chat lists are capped, because `client_print(0, ...)` is one reliable message per client per line and an overflow drops the player. 0.10.182 changed the question from "this server" to "these player ids", with rows matched back on the exact bytes sent, and the reply is believed only when it carries one row per id asked. 0.10.183 fixed a false zero the rework left reachable: a renamed liveness key would have read as nobody live with every other check passing.
- **Admin-only detail (0.10.186, fleet 11-21).** Connected `ADMIN_RCON` holders get a private list of rostered players with no live session, and the plugin log gains one line per player per reading.
- **Auto-start arm and a private nudge for officials (0.10.187, fleet 11-25).** For `.ktp` and `.ktpOT` the plugin tells the backend which players are on teams for a match about to go live, from the password accept through ready-up, so a signed-in client can start its own session first. During an official ready-up, a player the backend reports without a session gets one private chat line asking them to start the client. Types that take no password never arm, since anyone could otherwise arm a whole server.
- **Boundary lines carry the producer's clock (0.10.185, fleet 11-12).** `KTP_MATCH_START` and `KTP_HALF_END` gained an `event_epoch` property. The stats daemon had stamped a half's start with its own clock when it got round to reading the line, while every capture stream carries the game server's; any ingest backlog put the first events of a half before its recorded start, and those rows were rejected. The property is appended last, so a daemon that does not read it parses both lines as before.
- **A log buffer too small for its own lines (0.10.184).** `log_ktp` formatted into a 256-cell buffer and several lines needed more, so their tails were silently cut. The buffer is now 512 cells and static, and a test renders every `log_ktp` call at its worst case and fails if any exceeds it.
- **`ktp_match_aborted` forward and a public include (0.10.188, merged 11-26; not yet fielded at the time of writing).** A second-half `.cancel` and a `.forcereset` had fired no forward at all, so the demo recorder's match window stayed open until its own timeout. They deliberately do not fire `ktp_match_end`, which stats consumers treat as a result. `ktp_matchhandler.inc` now declares every forward the plugin registers, so a consumer whose handler signature drifts gets a compile error, and a test checks each declaration against its `CreateMultiForward` call.

### KTPCvarChecker 7.46 (fleet 11-13)

`cl_upspeed` joined the observe-only tier: queried once at settle and logged, so that a ruling on it can start from measured values. A test pins that the published-cvar gate never reads the observe table, so an observation cannot turn into a documentation obligation.

### KTPHLTVRecorder 1.7.4 and 1.8.0

**1.7.4** (fleet 2026-09-29) changed no source. It is a rebuild against KTPAMXX's `ktp_discord.inc`, which latches the relay prewarm to once per process; the 1.7.3 build on the fleet predated that include and sent a `GET /health` to the Discord relay on every map change. Those requests absorbed the relay's scale-from-zero cold start and logged curl timeouts, and real embeds sent in the same window could be lost. The relay was also given one always-warm instance on 09-28. The build scripts gained provenance fixes in the same period: a failed build prints a failure banner, an unknown commit SHA is no longer baked silently, and the build time can be overridden so a build is replayable.

**1.8.0** (cut 2026-11-25; not yet fielded, it needs KTPMatchHandler 0.10.188) logs `MATCH_WINDOW_CLOSE` on the new `ktp_match_aborted` forward, which fires on a second-half cancel and on a force-reset, with `reason=` where a score would be. That closes at the source the gap the renamer has bounded heuristically since September. The plugin now builds against `ktp_matchhandler.inc`, so a forward signature that drifts is a compile error instead of a handler that never fires.

### HLStatsX: Shot Misses, Causal Links, and Half Boundaries

`ktp_shot_miss_events` (migration 052, 11-03) stores the trace ray of a shot, which the shot row could not carry: its worst-case line already sat within fifty bytes of the engine's log truncation. Migration 054 and its consumer (11-05, daemon restarted 11-06) record which life-end a frag and its assists belong to, a link the producer already knew and consumers had been inferring from timestamps.

Two fixes concerned the half interval that every producer-clocked row is proved against. A half that started again after its interval had been closed kept the aborted interval, so every event-time-gated stream in the replay was dropped; `ktpReopenReplayedHalfInterval` (11-06) clears the end time when the map matches and the interval is from the same session, and declines by name otherwise so a genuinely reused match id still fails closed. Then the boundaries themselves moved to the producer's clock (11-11, with KTPMatchHandler 0.10.185): the start time had been the daemon's `NOW()` when it processed the line, so any ingest backlog put the go-live snapshot before the half began and those rows were rejected. Both were live by the 11-13 restart, which also began storing untracked move-census windows labelled as such instead of refusing them.

The last fix of the window (11-25) was in gap repair. The resend request listed sequences unquoted and comma-separated, and the engine's tokenizer makes a comma its own token, so the producer saw only the first sequence of every request. The list is now quoted, and a selftest runs the real request through replicas of the engine's tokenizer.

### Verify and Soak: Exit Codes That Mean What They Say (10-24 → 11-16)

Every wave is signed off against `ktp-verify-deploy.py`, and on 10-26 an overdue verify printed that its credential was not configured and exited 1, the same status as a run that walked all 24 instances and found drift. The exit codes were separated (10-30): 0 and 1 are verdicts about the fleet, 2 means the reference instance was unreachable, 3 is the freshness guard's refusal, 4 is a refusal before starting, and the refusal text says that no host was contacted. `deploy-to-fleet.py` got the same treatment (11-09). The documentation was also corrected on two points that had been read wrongly: a deliberately staged `.new` reads RED, because a fresh stage and a failed swap are the same shape on disk, and `--check-runtime` compares each instance's loaded build against the *reference instance*, so it answers "did every instance load the same build", not "did the intended build go live".

`scripts/run-fleet-script.py` (10-26) replaced a throwaway shim that had been rewritten from memory for every wave: it resolves the fleet credential into the child process's environment only, wires in the version rows, and never forwards the freshness guard's override variables. From 11-16 the nightly post-restart soak runs the verify with `--check-runtime`, comparing loaded plugin builds over rcon rather than only files on disk, with the rcon credential read at run time and never copied.

### Wave Gates Learned from Near Misses (11-04 → 11-13)

- **Native resolution (11-04).** A plugin wave was staged from a commit that added a native to both the DODX module and the plugin's capture include; only the plugin half was staged. AMXX resolves a plugin's natives table at load, so the swap would have failed that plugin on every instance, and nothing on the host reports a bad load. It was caught and unstaged before 03:00. `stage-wave.py` now refuses a `.amxx` that references a native the fielded modules do not export (`scripts/ktp-check-plugin-natives.py`), with an override for the case where the module half is in the same wave.
- **`cancel` (11-04).** The unstaged wave then had no resolved state: the ledger knew only `reconcile`, so the cancelled wave blocked the wave that fixed it. `ktp-wave-ledger.py cancel` records a wave unstaged before its swap, and refuses unless it can read from the fleet that the artifact is not live and no matching `.new` remains.
- **The row's claim, not a hash anywhere on it (11-09).** The row-flip gate passed whenever the incoming md5 appeared anywhere on the version row, and the staging convention wrote it into the row's notes at stage time, so the gate was satisfied hours before activation by the sentence recording that the row had not been flipped. The gate now requires the row to *claim* the build as live.
- **Re-pinning the audit baseline (11-12).** The weekly audit compares the fleet to `provision/expected-binaries.conf`, a second hand-kept record of the same hashes that every engine or module wave left stale. `reconcile` and `sweep` now report a stale pin, and `repin-expected` prints or writes the replacement for a PR.
- **Sign-off through the wrapper (11-13).** The morning-after command `stage-wave.py` prints now goes through `run-fleet-script.py`, so the documented sign-off is runnable as printed.

### CI Runners Split by Privilege (11-10 → 11-14)

The tier-2 integration workflow is the one workflow a pull request reaches, and its self-hosted runner ran as root on the production data server. Three changes closed that together. The four jobs that need root (the fleet audit's collect, notify and promote steps, and gated report regeneration) moved to a separate `ktp-ops` runner that serves no pull-request workflow (11-10). The tier-2 runner was reinstalled under an unprivileged account, and the job's first step now fails if it finds itself running as uid 0, so a runner re-installed as root turns the required check red instead of running PR code as root (11-11). Fork pull requests no longer run on it at all (11-10).

The same week settled how merged scripts reach the production script directory. `scripts/ktp-ci-install` (11-10) lets CI install only the paths on a reviewed allowlist, from a root-owned mirror checked against the repository tip, through one generated sudoers rule per row, on a third unprivileged runner. It refuses anything off the list, unrecorded, hand-edited or symlinked, and never installs the installer itself.

Other CI work in the period: the Tier-2 build of the reviewed KTPMatchHandler refuses any tree but the pinned commit (10-01); a test compares the runner's stage manifest against its disk on every run (11-12); Lane B gained scenarios for voice commands, hand signals, own-weapon kills and door holds as the plugins grew those captures; the test base image build moved off a runner image whose default seccomp profile refuses 32-bit `socketcall` (11-14); and guard tests were moved onto a shared helper that blanks comments before matching, so prose about the code cannot satisfy a test of the code (11-06).

### Data-Server Operations (11-01 → 11-22)

- **Read-only database access by construction (11-13).** `scripts/ktp_mysql_ro.py` runs data-server reads as a login granted only `SELECT`, authenticated by socket so no password exists, and refuses to send a query unless the server confirms on that connection who it is and what it may do. Column-level grants followed (11-22).
- **Automatic restarts on package upgrade (11-11).** An unattended security upgrade restarted the anti-cheat API, nginx and every HLTV proxy mid-morning through the distribution's needrestart hook. Those units are now deferred: upgrades still land and the services are restarted by hand outside match time.
- **Retention (11-10).** Official match demos are kept permanently; 12-man and scrim demos are cut to 30 days. The HUD observer's per-match archive, which had no pruner at all, follows the same windows.
- **Ingest monitoring (11-11 → 11-25).** `hlstatsx-ingest-monitor.py` now reports a half that lost only its opening rows behind an ingest backlog, and open sequence gaps on the kill and damage streams, neither of which reached the existing total-loss floor.
- **A daily schema check (merged 11-11).** A timer unit runs the anti-cheat repository's migrations-applied check against the live schema, with its success stamp aged by the health check once installed.

### KTPR: Reliability and Per-Minute Counting (11-03 → 11-27)

Performance weighting was switched on in the weekly ladder on 11-03. The flag had been a no-op: the fetch pulled every match report's full payload in one request and timed out, so every match fell back to an even split. Selecting only the ratings block fixed it, for a small measured gain in predictive accuracy. A reliability report (11-10) gave KTPR an error bar by correlating each player's two halves of a match and stepping up to a full match, published without side adjustment and labelled as such. The challenger-versus-champion decision in the weekly job moved from a flat margin to a paired test (10-28). The last change of the period (11-27) made KTPR v2 count its components per observed minute and publish each player's observed seconds, so a player seen for part of a half is not rated as if present for all of it.

### KTPAdminBot (High Level)

The private Discord admin bot kept pace with the surfaces around it. Over the period it gained command groups for central bans and for linking a player's accounts, with a confirmation step that cannot be skipped on the destructive operations (August); support tickets from the league website mirrored as Discord threads (08-30); and a reworked review alert, tested against the API's own payload (November). Team and free-agent registration commands were retired in favour of the website. Its fleet-operations commands were updated for the engine's per-phase spike counters. The repository also gained a compile-and-import gate and tests that actually run in CI.

### KTPProfileAggregator (High Level)

The private telemetry aggregator grew from frame-profiler and spike lines to the engine's network telemetry as each engine cut added a record type: per-interval network and lag-compensation summaries (August and September), rewind records (09-04), per-session and per-client network records (September and October), and stall and acknowledgement-gap fields (10-30). It also began reporting when its own log-tail window overran instead of losing the excess silently (10-30), then sizing that window from the overruns it observed (11-07). Its tables feed the daily performance rollup, the match-report connection block and the weekly outlier report described above.

### Playoffs, the Linux Client, and the Admin Audit Trail

Season 10 playoffs ran on the site in November: captain-reported series (11-02), brackets that seed up to sixteen slots per division (11-09), and seeding that refuses to run off an unfinished regular season or an unresolved tie (11-12, 11-15).

A Linux build of the anti-cheat client was developed through November and was in testing at the end of the month, slated for 0.8.4, which had not been cut. The ruleset was amended ahead of it (§4.1.e and §3.9, 11-15, simplified 11-23), and §3.9's retention wording was corrected on 11-12.

The site's admin area was reorganised in the last week of the month: navigation regrouped by how often each area is used (11-26), and an audit trail of admin actions written by the database itself rather than by application code, rolled out in batches by area from 11-26 to 11-28, with an activity log page to read it.

---

## Related Documentation

> For granular per-version changelogs, see the `CHANGELOG.md` in each project's repository.

- [TECHNICAL_GUIDE.md](./TECHNICAL_GUIDE.md) - Architecture and implementation details
- [README.md](../README.md) - Quick start and command reference
- [CHANGELOG.md](../CHANGELOG.md) - Detailed version history

---

*Last updated: 2026-11-28*
