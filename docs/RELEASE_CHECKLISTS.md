# Release checklists — C++ layer and KTPAntiCheat

Moved out of the stack-root `CLAUDE.md` on 2026-07-27. The **plugin** bump checklist lives in the stack root's `version-bump` skill (short, used constantly); these two are longer and consulted per-release.

> 🔴 **ACTIVATION DAY RULE (operator ruling 2026-10-09): fleet activations happen on a Monday–Saturday morning; SUNDAY is the only forbidden day.** A staged `.new` activates at the 03:00 ET restart of the morning it swaps in, so the rule is judged by the **activation** day, not the staging day — a wave staged Saturday night activates on Sunday, the league match day, and is forbidden — while a Friday-night stage swapping in at Saturday 03:00 is ordinary work, because **Saturday is NOT a match day** and must not be dressed as an emergency. **Stage Sunday–Friday evening**, and keep fleet config sweeps (`distribute/`, cvars) out of match play the same way.
> ⛔ **Exception: an emergency patch** (a fix for something broken in production right now) may go out any day, but only as the **operator's named call** — never on an agent's judgment. `stage-wave.py` refuses a SUNDAY activation unless given `--emergency "<reason>"`, and records the reason in the wave ledger.

### Module / Engine Release Checklist (KTPReHLDS, KTPAMXX, KTPReAPI, KTPAmxxCurl)

**Why this exists:** plugins have their own checklist, which forces a README/CHANGELOG touch on every bump. The C++ layer had no equivalent — it deploys by md5 verification, and docs got updated only when someone remembered. The 2026-07-19 documentation audit found *every* C++ repo had drifted worse than *every* Pawn plugin, including an `extensions.ini` path that was wrong in five files and would silently degrade a server to vanilla HLDS. Step 3 is the leg that was missing.

**1. Commit before you build.** Build scripts bake the git SHA (and a `-dirty` marker) into the binary, and KTPAMXX additionally bakes a per-minute build timestamp. Commit the change first, then build the artifact you intend to ship. **Never rebuild after md5-verifying** — the md5 moves and the verification is void. Local rebuilds are not reproducible; the fleet md5 is the truth, not a local one.

**2. Version identity is the md5, never the banner.**
- **ReHLDS:** the version is what you write in the CHANGELOG title. Do *not* hand-edit `rehlds/version/version.h` `VERSION_BUILD` — `appversion.h` is generated at build time from `git rev-list --count` (`rehlds/version/appversion.sh:48`), so the console banner drifts from the CHANGELOG by design (`version.h` reads 904 while the shipped cut is `.929`).
- **KTPAMXX:** console stamps `<ver>.<buildno>`; any rebuild churns it.
- **ReAPI / AmxxCurl:** `reapi/version/version.h` and the CMake project version.

**A drift-baseline PR (e.g. a re-pin of `provision/expected-binaries.conf` for `scripts/audit-fleet-drift.py`) goes stale the same way, on a shorter clock.** Its md5 pins are only ever as current as the fleet was when the PR was opened. If a nightly `.new` wave lands before the PR merges, the pins are already wrong at merge time — merging it either reports drift that isn't real, or silently stops flagging drift that is. **Re-derive the baseline against the live fleet at merge time, never at PR-open time**, and never treat a repo-vs-`CLAUDE.md` comparison as an independent check of the fleet — both are documents, and a wave can move ahead of either one without moving the other.

**3. Docs — do not skip.**
- CHANGELOG entry for the cut. If a change was reverted before shipping, say so in the same entry; a changelog that documents a reverted flag is worse than silence.
- **Re-verify the README build command from a clean clone's perspective, not your tree.** Gitignored maintainer wrappers (`build_linux.sh`) are invisible to a clone and are the single most common rot here.
- **Re-verify install paths against a live host**, not memory. Both the file location *and* its contents.
- If a build system, path, or config location changed, **grep the whole stack for the old string** — these errors propagate across repos and outlive the change by months.

**4. Stage and deploy.** Use **`KTPInfrastructure/scripts/stage-wave.py`** — the standard fleet-staging tool. It drops `<file>.new` on all 24 instances *and* enforces the discipline this step depends on: the pre-stage attribution gate (won't stack onto an existing `.new`), `--expect NAME=MD5` md5-pin (won't ship an accidental rebuild), `--base NAME=owner/repo@sha` build-base record (**required** — see step 5), perms mode-match, md5 24/24 verify, and it prints the morning-after `ktp-verify-deploy.py` command. It never restarts a server. If staging by hand instead, drop the artifact as `<file>.new` in its real directory. The nightly auto-swap glob is **explicit, not recursive** — `serverfiles/*.new`, `ktpamx/dlls/*.new`, `ktpamx/modules/*.new`, `ktpamx/plugins/*.new`. Any new deploy path requires an explicit edit to `scripts/ktp-scheduled-restart.sh.example` (the tracked source of the installed script) and a re-install on every game host. KTPAMXX ships alone on its own nightly, never stacked with an engine cut.

**5. Post-activation verify** (fleet is **24** instances):
- md5 matches on 24/24, no leftover `.new`.
  ⚠️ **"Zero `.new`" is only the right assertion when nothing is deliberately staged.** A fresh stage and a failed swap are the same shape on disk, so a bare zero-`.new` check alarms on correct work — which is how a check stops being read. What holds is **zero `.new` not accounted for by an open wave**: read the ledger first (`ktp-wave-ledger.py sweep` already reports a staged `.new` in no pending wave) and name the expected stages before counting.
  ⚠️ **`ktp-verify-deploy` is a POST-activation gate and scores a staged `.new` as `overall=RED` on every instance, the reference included.** Run it the night before an activation and it reports a fault on a correctly staged fleet — `drift`, `extra`, `missing` and `missing_partial` all zero with `new_files` the only cause is that shape, and halting the wave on it is the expensive mistake.
  ⚠️ **`--check-runtime` GREEN proves every instance loaded the same build as the REFERENCE, not that the intended build went live.** The comparison is reference-relative, so a reference that also failed to swap reads GREEN fleet-wide on the old build. ➡️ **Read the plugin's own version cvar over rcon for the absolute answer**, with a nonsense-cvar control on the same socket so an empty body is distinguishable from a wrong one.
  ⚠️ **When one wave ships a module and a plugin that binds its new natives, verify BOTH on every instance.** A half-swapped instance runs the new plugin against the old module, silently loses that instance's stats, and keeps serving — so a sweep that stops at the first artifact's 24/24 can report a healthy fleet over a mismatched one.
- **Flip the version-table row STAGED→LIVE** (the rows live in the stack root's `fleet-versions` skill) with the md5 you just verified — the fleet md5 is the source of truth, not the row's prior claim. Skipped flips have left rows a full version behind a correct fleet more than once, and two rows went stale out of a single wave.
  🔑 **This step is now GATED, not remembered.** `stage-wave.py` records each artifact's basename, md5, intended row version and **build base** at stage time and refuses to stage the NEXT wave while an earlier one has activated and its row still names the build it replaced. Two rows skipped in one wave is a process defect, not two mistakes — the control that failed was "someone comes back in the morning", so the check sits on the action that was going to happen anyway. Editing the row is what clears it; there is no second command to remember.

  ```bash
  python3 scripts/ktp-wave-ledger.py reconcile   # re-reads the fleet, then gates on the version rows
  python3 scripts/ktp-wave-ledger.py status      # what is pending, and what has activated
  ```

  🔑 **`reconcile` checks the RESTART, not the wave.** The 03:00 swap activates every staged `.new`, whoever staged it, so `reconcile` reads every pinned artifact and every staged `.new` on all 24 instances and keeps a wave open until the whole fleet agrees with the version rows, even when no wave is due. `ktp-wave-ledger.py sweep` is the same read without marking anything. **Nothing runs it on a schedule**: the systemd unit in `systemd/` is retired because the version rows and the ledger live on the workstation. Run `scripts/ktp-wave-sweep.py` there when a stage may have gone around `stage-wave.py`. Otherwise the next `stage-wave.py` run finds it only if its `.new` is still waiting.

  🔑 **Re-pin `provision/expected-binaries.conf` in the same hour, for any wave that moved the engine, core, dodx, reapi or amxxcurl.** That file is the weekly fleet audit's baseline, and the audit runs on the data server where neither the rows nor the ledger can be read, so it is a second record that nothing else updates. `reconcile` and `sweep` report `EXPECTED_STALE` and exit 1 while a pin lags the whole fleet; `python3 scripts/ktp-wave-ledger.py repin-expected --write` rewrites the stale values, and the change goes in as a PR. Plugin waves do not touch it: plugins are compared host-to-host, not pinned.

  Exit **1** means the row is stale (the fleet moved, the record did not). Exit **2** means it could not check — an unreadable rows file or an unreachable fleet is never reported as a pass. `--no-fleet` checks the row against the recorded md5 alone and says so in its output; `--allow-unreconciled` on `stage-wave.py` overrides the gate, for a deliberate stack only.
  ⚠️ **If the wave did NOT activate cleanly, do not flip the row to clear the gate** — find the leftover `.new` first (`ktp-verify-post-swap.sh`). A gate satisfied by a wrong edit is worse than one that blocked.
  📌 The ledger lives at `$KTP_WAVE_LEDGER_DIR` (default `~/.ktp/waves`), outside this public repo. `ktp-wave-ledger.py` defaults to `.claude/skills/fleet-versions/SKILL.md` one level above the checkout; set `$KTP_CLAUDE_MD` (or pass `--claude-md`) if the file you want checked is somewhere else.

  🔴 **`--base NAME=[owner/repo@]<sha>` is REQUIRED, and the reason is that it cannot be recovered afterwards.** The md5 answers *"is this the same file"* and never *"has this moved since"*. **Reproducibility is per ARTIFACT CLASS, and reading it as "none of them" talks you out of the one check that catches a wrong build.** A plugin built by its own repo's `compile.sh` bakes a per-minute `KTP_BUILD_TIME` and the C++ side bakes a build-id and `__DATE__` — for those, **rebuilding candidate commits and comparing md5s returns a MISMATCH for the base that actually built it**, and reads as *"none of these built it"*. **KTPAMXX's in-tree plugins (`stats_logging.amxx`, `admin.amxx`) bake neither a sha nor a timestamp, so they DO reproduce from their commit** — against the same `amxxpc`, which no commit pins. `--base` is required for that class too: it is what keeps the check a one-liner instead of an archaeology exercise. Stage time is the last moment it is knowable, which is why it is a gate rather than a checklist line. `--allow-missing-base` overrides and writes a positive **NOT RECORDED** into the ledger; a dirty build tree is recorded verbatim as `<sha>-dirty`, because that says the artifact is *not* that commit.
- Cores: `find /tmp -maxdepth 1 -name 'core.*' ! -name '*.bt' ! -name '*.reported' -mtime -1` — **not** the game trees. `core_pattern` is `/tmp/core.%e.%p.%t`, so a game-tree search matches only `core.so`/`core.ini`/`core.wav` and looks clean whether or not anything crashed. Exclude the crash reporter's `.bt` and `.reported` sidecars, which also match `core.*` and are rewritten when a core is re-processed, so they read as a fresh crash on a clean night. Pair it with the same count without `-mtime` as a control: a host with no cores at all answers 0 to both.
- `ktp_extension_loaded` — proves extension mode actually initialized. A missing or misplaced `dod/addons/extensions.ini` returns silently (`sys_dll.cpp:1077`) and degrades the server to vanilla HLDS: no wall-penetration fix, no cvar enforcement, no match handler.
- **Re-sync the Tier-2 runner stack** — see the section below. This is the step that keeps a Tier-2 green meaning anything.

### Tier-2 runner re-sync

The Tier-2 runner is a **must-match-fleet** environment: a green suite is evidence *only* because it ran against the stack production runs. The detector is `scripts/ktp-tier2-stack-drift.py`, inside the 6h `ktp-tier2-heartbeat` cron, and it alerts `ok -> drift` within hours of a wave; this section is what acts on that alert. A runner left on the pre-wave stack does not merely fail to inform, it misinforms.

**When.** After post-activation verify passes — never before. The runner mirrors the LIVE fleet, so syncing from an instance whose state is not yet verified relocates an unverified stack rather than establishing anything. The deliberate exception is a *pre-activation gate*, where the runner is meant to LEAD the fleet; that is `stage-runner.py`'s job, not this one.

**What the operator runs**, from the workstation:

```bash
export KTP_TIER2_SSH_HOST=<data server>        # the runner is co-located there
export KTP_TIER2_SSH_KEY=~/.ssh/id_ed25519     # that box is keys-only
export KTP_DRIFT_REF_HOST=<atlanta baremetal>  # the same reference the tripwire uses
export GAME_SSH_PASSWORD=<fleet dodserver>

python3 scripts/sync-runner-stack.py           # report only — nothing is written
python3 scripts/sync-runner-stack.py --apply   # do it
```

Without `--apply` the tool only reports. With it, it backs up each drifted file on the runner before overwriting, and re-reads the md5 after the pull *and* after the push. It refuses while a Tier-2 run is live, and refuses while the reference instance is holding staged `.new` files, because a sync into a pending wave is stale again at the next 03:00 — `--ignore-running` and `--ack-pending-wave` override each, and say so in the output.

⚠️ **A KTPInfrastructure merge to `main` starts a Tier-2 run within seconds** (`push:` on `main` in `tier2-integration.yml`), so a sync right after a merge is refused as in flight. Wait for that run to finish; never reach for `--ignore-running` to get past it.

**What it deliberately does not cover.** Each of these needs its own look on every wave:

- **Test-mode plugins.** KTPMatchHandler and KTPPracticeMode are `KTP_TEST_MODE` builds; byte-equality with the fleet would be *wrong*, so md5 says nothing about them. Check with `stage-runner.py --show`.
- **KTPHudObserver.** `tier2-integration.yml` rebuilds it from upstream every run, so a copy from the fleet is overwritten within one run.
- **Runner-local configs.** The tripwire and this tool cover every other config; the names in `CONFIGS_RUNNER_LOCAL` (`ktp-tier2-stack-drift.py`) are neither compared nor copied, each for the reason written there.

**No live key belongs on the runner.** `hud_observer.cfg` and `reservations.ini`, and any suffixed copy of either, must be absent; the tripwire reports one that is an hour old. `hltv_recorder.ini` came across with the first hand copy of a fleet tree, and no workflow writes it. Nothing reads it in a run, because the runner's `plugins.ini` does not load KTPHLTVRecorder. After any hand copy of a fleet tree, replace it with the blank `config/local/hltv_recorder.ini`, which leaves the plugin's API calls off even if it is loaded later. The live file also names a real proxy, so a dummy key alone would still send that proxy requests:

```bash
# on the data server, from an up-to-date checkout, with no Tier-2 run in flight
for t in serverfiles serverfiles-2; do
  install -o ktp-tier2 -g ktp-tier2 -m 600 config/local/hltv_recorder.ini \
    /opt/ktp-tier2-runner/$t/dod/addons/ktpamx/configs/hltv_recorder.ini
done
```

**Confirm it landed** by making the tripwire agree, not by re-reading the tool's own output:

```bash
ssh <data server> 'KTP_TIER2_DRIFT_STATE=$(mktemp -u) /usr/local/bin/ktp-tier2-heartbeat.sh'
```

⚠️ A hand run is not read-only. Its own state stays untouched without `--write`, but the drift leg
(`ktp-tier2-stack-drift.py`) saves its drift-age state on drift and clears it on a clean run. Point
`KTP_TIER2_DRIFT_STATE` at a throwaway path, as above, or the hand run rewrites what cron reads next.

### KTPAntiCheat Release Checklist (Desktop + API)

Full step-by-step in `KTPAntiCheat/docs/RELEASE.md`. Critical rule: **the version is single-sourced in `KTPAntiCheat/Directory.Build.props`** (D1, since 0.7.2) — bump it there and never add a per-project `<Version>` back to a csproj (that overrides the props value). Core/Desktop/Api inherit it, and the client display version reads from `KTPAntiCheat.Core`'s assembly, so a bump that misses Core ships a binary reporting the OLD version (caught 2026-05-07: 0.4.4 launched showing "0.4.2") — the single source is what prevents that. Run `vac-safety-review` agent BEFORE building any change touching `KTPAntiCheat.Desktop/**` or `KTPAntiCheat.Core/**`.

**Standing per-release deliverables (EVERY version, not just scope-changing ones):** in addition to the `Directory.Build.props` version bump + CHANGELOG/README + SAFE_APIS rows, each release MUST also ship: (1) **guide version stamp** — bump the version in the tester landing (`docs/web/index.html` + `README.html`) and the admin guide (`docs/admin/ADMIN_GUIDE.html` `Rev:` line + dated entry) so the guides never lag the client; (2) **pastable Discord announcement** — compose from `KTPAntiCheat/docs/RELEASE_ANNOUNCEMENT_TEMPLATE.md`, save to the **stack-root** `N:\Nein_\KTP Git Projects\discord-embeds\anticheat-<ver>-announcement.md` (where 0.7.1–0.7.3 live and where RELEASE.md step 13's `../../discord-embeds/` resolves — NOT the repo-local `KTPAntiCheat/discord-embeds/`, where 0.7.4's landed by mistake); (3) **signed exe on the operator Desktop** — copy the signed single-file exe to `KTPAntiCheat-<ver>.exe` on the Desktop resolved via `[Environment]::GetFolderPath('Desktop')` (OneDrive-redirected on this box; NOT `%USERPROFILE%\Desktop`). RELEASE.md steps 6/8/13/14 (step 12 is the PUBLIC-COPY GATE, added 2026-07-27: run it BEFORE writing any tester-page or announcement text — publish outcomes, never posture, and a server-side-only release gets ONE line rather than internals).

---
