# Tier 2 Integration Tests — Self-Hosted Runner Setup

This doc walks the operator through registering and configuring a
GitHub Actions self-hosted runner to run the Tier 2 integration test
suite (`.github/workflows/tier2-integration.yml`).

## Why self-hosted (vs GitHub-hosted)

`hlds_linux` is a 32-bit binary that requires a real ext4 mount (per
memory `wsl_drvfs_hlds_incompatibility.md` — DrvFs `_stat` rejects
metadata and core-dumps the engine). It also needs ~50MB of game assets
+ `libsteam_api.so` + the KTPAMXX core stack pre-staged. Bundling all
that into a GitHub-hosted runner image would inflate setup time to >5
min per CI run; a self-hosted runner with the tree pre-staged drops that
to <30s.

## Prerequisites

- A Linux box with ext4 (NOT WSL DrvFs, NOT NTFS, NOT NFS). Bare metal,
  VPS, or LXC container. Memory: ~512MB free; disk: ~200MB for the test
  serverfiles tree. CPU: 2 vCPU minimum.
- 32-bit runtime libs installed:
  ```
  sudo apt install -y libc6:i386 libstdc++6:i386 libcurl4:i386
  ```
- Python 3.12+
- A GitHub account with admin access to the
  `afraznein/KTPInfrastructure` repo (to register the runner token).

## Runner registration

1. **Get the registration token** — GitHub admin only:
   - Repo `Settings` → `Actions` → `Runners` → `New self-hosted runner`
   - Select Linux x64
   - Copy the `./config.sh --url ... --token ...` line shown on the
     setup page (the token is single-use and expires in ~1h)

2. **Install the runner** on the box:
   ```bash
   mkdir -p ~/actions-runner && cd ~/actions-runner
   # Use the latest release URL from the GitHub setup page (changes)
   curl -o actions-runner-linux-x64.tar.gz -L \
     https://github.com/actions/runner/releases/download/<version>/<artifact>
   tar xzf actions-runner-linux-x64.tar.gz

   # Use the token from step 1. Add the `ktp-tier2` label so our
   # workflow's `runs-on: [self-hosted, ktp-tier2]` matches.
   ./config.sh --url https://github.com/afraznein/KTPInfrastructure \
               --token <TOKEN_FROM_STEP_1> \
               --labels ktp-tier2 \
               --name ktp-tier2-$(hostname) \
               --unattended
   ```

3. **Install as a systemd service** so it survives reboots, as the
   unprivileged `ktp-tier2` user, **never root**:
   ```bash
   sudo ./svc.sh install ktp-tier2
   sudo ./svc.sh start
   sudo ./svc.sh status   # should show 'active (running)'
   systemctl show actions.runner.*ktp-tier2* -p User   # User=ktp-tier2
   ```
   Pull-request code runs on this runner, so the workflow's first step
   refuses to run as uid 0. `ktp-tier2` owns `actions-runner/` and
   `serverfiles/`, reads two files in `/etc/ktp` (below) and has no sudo.
   `toolchain/`, the stack manifests and the `stack-bak-*` directories stay
   root-owned. The cutover from a root runner, and its rollback, are in
   `docs/runbooks/TIER2_RUNNER_NONROOT_CUTOVER.md`.

   `sync-runner-stack.py` and `stage-runner.py` SFTP in as root: an
   overwritten file keeps its owner, but a **new** file or directory lands
   root-owned and a root-owned directory blocks the runner's writes. After a
   sync, `chown -R ktp-tier2:ktp-tier2 /opt/ktp-tier2-runner/serverfiles`.

## Stage the test serverfiles tree

Tier 2 expects a writable serverfiles tree at
`$KTP_HLDS_SERVERFILES` (default: `/home/runner/ktphlds-test/serverfiles`).
The tree must contain:

| Path | Source artifact | Notes |
|---|---|---|
| `hlds_linux` | KTP DoD Server | binary, 32-bit |
| `engine_i486.so` | KTP-ReHLDS build output | engine extension |
| `libsteam_api.so` | KTP DoD Server | KTP-specific (76KB, NOT 375KB stock) |
| `dod/addons/ktpamx/dlls/ktpamx_i386.so` | KTPAMXX build output | scripting platform |
| `dod/addons/ktpamx/modules/dodx_ktp_i386.so` | KTPAMXX build output | **with test natives** |
| `dod/addons/ktpamx/modules/reapi_ktp_i386.so` | KTPReAPI build output | engine bridge |
| `dod/addons/ktpamx/modules/amxxcurl_ktp_i386.so` | KTPAmxxCurl build output | HTTP module |
| `dod/addons/ktpamx/plugins/KTPMatchHandler.amxx` | **TEST-MODE build** | from `compiled/test/` |
| `dod/addons/ktpamx/plugins/KTPWitness.amxx` | KTPInfrastructure | from `tests/integration/witness/compiled/` |
| `dod/addons/ktpamx/plugins/KTPHudObserver.amxx` | DoD-hud-observer build | required for `test_hud_observer_contract.py` |
| `dod/addons/ktpamx/plugins/KTPPracticeMode.amxx` | **TEST-MODE build** (`KTP_TEST_MODE=1 bash compile.sh`, from `compiled/test/`) | required for `test_practice_mode_grenade_refill.py` (needs `amx_ktp_prac_test_enable` + entry diagnostic) |
| `dod/addons/ktpamx/plugins/KTPScoreTracker.amxx` | **TEST-MODE build** (`KTP_TEST_MODE=1 bash compile.sh`, from `compiled/test/`, 1.1.7+) | required for `test_score_tracker_capout.py` (needs `amx_ktp_score_test_capout` / `amx_ktp_score_test_reset`). Stage with `stage-runner.py --as KTPScoreTracker.amxx`; until it is staged and listed below, that file skips |
| `dod/addons/ktpamx/plugins.ini` | (test-mode config) | must list KTPMatchHandler + KTPWitness + KTPHudObserver + KTPPracticeMode + KTPScoreTracker |
| `dod/addons/ktpamx/configs/dodserver.cfg` | (minimal test config) | rcon_password must equal `KTP_TEST_RCON_PASSWORD` |
| `/etc/ktp/tier2-test-rcon.env` | runner box, `root:ktp-tier2` 640 (`discord-relay.conf` the same; never group-writable, the root heartbeat cron sources it) | `KTP_TEST_RCON_PASSWORD=<value>`; the workflow masks it and exports it to pytest. Never commit the value |

**Critical: KTPMatchHandler MUST be the test-mode build** (compiled with
`KTP_TEST_MODE=1 bash compile.sh`, output at `compiled/test/`) — production
build doesn't expose the `amx_ktp_test_*` rcons that drive the suite.

### Initial staging script (one-shot)

No staging script exists yet — it can be added as a follow-up if multiple
runners get registered. For the first (and likely only) runner, the
manual procedure below covers the bootstrap.

```bash
# As the runner user
mkdir -p ~/ktphlds-test/serverfiles
cd ~/ktphlds-test/serverfiles

# Copy from local KTP dev tree (one-time bootstrap)
rsync -a /path/to/KTP\ DoD\ Server/serverfiles/ ./

# Override with test-mode KTPMatchHandler
cp /path/to/KTPMatchHandler/compiled/test/KTPMatchHandler.amxx \
   dod/addons/ktpamx/plugins/

# Override with KTPWitness
cp /path/to/KTPInfrastructure/tests/integration/witness/compiled/KTPWitness.amxx \
   dod/addons/ktpamx/plugins/

# Stage KTPHudObserver (required for test_hud_observer_contract.py).
# Build with the standard amxxpc Docker invocation in
# `DoD-hud-observer/CLAUDE.md` § "Compiling the AMXX Plugin", or pull
# from the KTPInfrastructure CI artifact (Tier 1 smoke produces it).
cp /path/to/DoD-hud-observer/compiled/KTPHudObserver.amxx \
   dod/addons/ktpamx/plugins/

# Set permissions
chmod 755 hlds_linux
```

### Per-run refresh (CI-driven, future enhancement)

Once the basic setup is stable, the workflow can add a "refresh
artifacts" step that pulls the latest test-mode KTPMatchHandler +
KTPWitness from the workflow's checkout into the staged tree. This
removes the manual step of re-staging on every test-mode rcon change.

For now, refresh manually whenever:
- KTPMatchHandler.sma's `-DKTP_TEST_MODE` block changes
- KTPWitness.sma changes
- DODX module's test natives change (less frequent — needs full KTPAMXX rebuild)
- DoD-hud-observer/KTPHudObserver.sma version bumps (also bump the pin
  in `tests/integration/test_hud_observer_contract.py:EXPECTED_KTPHUDOBSERVER_VERSION`)

## Set repository variables

The workflow reads `vars.KTP_HLDS_SERVERFILES` for the path to the
staged tree. Configure via repo `Settings` → `Secrets and variables`
→ `Actions` → `Variables` tab → `New repository variable`:

- **Name:** `KTP_HLDS_SERVERFILES`
- **Value:** `/home/runner/ktphlds-test/serverfiles` (or wherever you
  staged the tree)

## Verify the setup

1. Trigger the workflow manually:
   - Repo `Actions` → `Tier 2 Integration` → `Run workflow`
   - Branch: `main`
   - Optional: bump `timeout_multiplier` to 2.0 if the runner is
     resource-constrained

2. The workflow should:
   - Verify all required artifacts present in serverfiles
   - Run the pytest suite (~10s if env-conditional, longer if everything
     unblocks end-to-end)
   - Pass with the same test counts the operator sees locally

3. If artifacts are missing, the verification step prints which one and
   exits 1. Re-stage and retry.

## After ANY restart of the runner service — count the listeners

`systemctl restart` reaches only the unit's cgroup. A `Runner.Listener` that
has been re-parented to **PID 1** sits outside it, survives the restart, and
goes on answering jobs beside the new one. Assert there is exactly one:

```bash
ps -eo pid,ppid,cmd | grep Runner.Listener | grep -v grep
```

**`PPID 1` is the tell.** Under `svc.sh install` the listener's parent is
`runsvc.sh`, never init, so a listener parented to 1 is an orphan from an
earlier service generation. Kill that pid, then restart the unit.

Two listeners means two workers race the same job, and **every symptom points
somewhere else**. On 2026-09-03 an Aug-31 orphan raced the systemd worker; the
loser lost on a shared `_diag/pages` file and exited **102 in two seconds**.
The job log ended in `Failed to CreateArtifact: (403) Forbidden` — which means
"job is completed", not a permissions problem; the token had been invalidated
by the duplicate. The suite step read `The operation was canceled`, not
`failed`. The PR under the job was never at fault: its `amxxpc` compile had
succeeded. Nothing in `systemctl status`, the job log, or the Tier-2 run
markers distinguishes this from a broken change.

**This is also checked mechanically** — `scripts/ktp-tier2-heartbeat.sh` counts
listeners on its 6h cron and alerts to Discord on `DUPLICATE runner listener`
(more than expected) or `no runner listener` (fewer), with the offending `ps`
lines in the embed. Config, no code edit: `KTP_TIER2_EXPECTED_LISTENERS`
(default 1) if a second runner is ever registered, `KTP_TIER2_WATCH_LISTENERS=0`
to stop watching. Covered by `scripts/test-tier2-heartbeat.sh` cases 12–12g;
run that against the **deployed** copy too, not just the repo one.

## Maintenance

- **GitHub runner self-update**: auto-updates by default; verify periodically with
  `cat ~/actions-runner/RUNNER_VERSION`.
- **OS package upgrades**: standard `apt update && apt upgrade` cadence.
  After kernel updates, reboot and verify the runner service comes back
  via `sudo ./svc.sh status`.
- **Test serverfiles updates**: bump artifacts whenever KTPMatchHandler /
  KTPWitness / DODX test surfaces change. The workflow's "verify
  artifacts" step catches missing files but doesn't validate version /
  hash — drift surfaces as test failures.

## Troubleshooting

**Job fails in seconds with `Failed to CreateArtifact: (403) Forbidden`, or the
suite step says `The operation was canceled`**
→ Count the listeners before you look at the PR. See "After ANY restart of the
runner service" above — both of those are what a duplicate worker looks like
from inside the losing job, and neither is about the change under test.

**"All required artifacts present" passes but tests skip**
→ The `KTP_HLDS_SERVERFILES` env var isn't being passed into the pytest
process. Check the workflow `env:` block; verify `vars.KTP_HLDS_SERVERFILES`
is set in repo settings.

**hlds_linux fails to boot** (`engine_i486.so: cannot open shared object`)
→ 32-bit runtime libs missing. Re-run the apt install line above.

**"DrvFs metadata rejected" / engine core dumps on boot**
→ The serverfiles tree is on a non-ext4 filesystem. Move it to ext4.

**Test 9c always passes (should be skip-marked)**
→ Test 9c is decorator-skipped as of KTPMatchHandler 0.10.123 with a
production-design rationale (`g_curlHeaders` persistent slist freezes
the auth header at boot-time secret per UAF-safety policy). If 9c isn't
skipping in your run, the test file's `@pytest.mark.skip(reason=
SKIP_REASON_9C)` decorator was lost during a merge — restore it.

## Cross-references

- `.github/workflows/tier2-integration.yml` — the workflow itself
- `tests/integration/conftest.py` — fixtures (hlds, discord_relay)
- `tests/smoke/boot_subprocess.py` — hlds boot helper used by the suite
- Memory: `wsl_drvfs_hlds_incompatibility.md`, `extension_mode_no_fakemeta.md`
