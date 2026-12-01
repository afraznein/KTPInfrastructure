# KTP Infrastructure

Server infrastructure, deployment automation, and operational documentation for KTP Day of Defeat competitive servers. *(Current version: see [CHANGELOG.md](CHANGELOG.md) — this header previously pinned a version string that drifted.)*

---

## Overview

KTP runs a multi-server infrastructure for competitive Day of Defeat matches — 24 game instances across five hosts plus a shared data server:

| Server | Type | Ports | Location |
|--------|------|-------|----------|
| Atlanta | Baremetal, 5 game servers | 27015-27019 | Atlanta, GA |
| Dallas | Baremetal, 5 game servers | 27015-27019 | Dallas, TX |
| Denver | Baremetal, 5 game servers | 27015-27019 | Denver, CO |
| New York | Baremetal, 5 game servers | 27015-27019 | New York, NY |
| Chicago | KVM VPS, 4 game servers | 27015-27018 | Chicago, IL |
| Data Server | 24 HLTV proxies, MySQL, HLStatsX, FastDL, file distributor, web/API services, CI runner | 27020-27043 | Atlanta, GA |

Chicago runs four instances by design — its 4 dedicated vCPUs measured best with a 1:1 instance-to-core layout, and the fifth instance was removed in July 2026.

Configure your server IPs in `deploy/config.yaml` (see Initial Setup).

---

## Quick Start

### Initial Setup

Before deploying, configure your credentials:

```bash
cd KTPInfrastructure

# 1. Copy example configs and fill in your credentials
cp deploy/config.yaml.example deploy/config.yaml
cp deploy/.env.example deploy/.env  # Optional: for environment variables

# 2. Edit deploy/config.yaml with your server IPs and passwords
# Or use environment variables in deploy/.env

# 3. Copy online config examples
cp config/online/discord.ini.example config/online/discord.ini
cp config/online/hltv_recorder.ini.example config/online/hltv_recorder.ini
```

**Note:** Files with credentials (`config.yaml`, `.env`, `*.ini`) are gitignored.

### Build All Components

```bash
# Build all components (outputs to artifacts/YYYYMMDD/)
make build VERSION=20260127

# Build specific component
make build-plugins VERSION=20260127
```

### Deploy to Servers

There are two deploy paths, and they are for different jobs.

**The production fleet takes a staged wave.** A binary is pushed to every instance as
`<file>.new` and swaps in at the 03:00 ET nightly restart; nothing restarts a server
mid-day. `scripts/stage-wave.py` is the standard entry point: it refuses to stage on top
of a leftover `.new`, refuses a binary whose md5 is not the one that was reviewed, can
pull the outgoing live build first (the fleet keeps no rollback copies), verifies the
stage on every instance, and records the wave in a ledger that `scripts/ktp-wave-ledger.py`
reconciles the morning after. See [scripts/README.md](scripts/README.md) and
[docs/RELEASE_CHECKLISTS.md](docs/RELEASE_CHECKLISTS.md).

```bash
python3 scripts/stage-wave.py --preflight-only     # is the fleet clean to stage into?
python3 scripts/stage-wave.py -f KTPMatchHandler.amxx --expect KTPMatchHandler.amxx=<md5>
python3 scripts/ktp-verify-deploy.py --help        # the morning-after check
```

The fleet-writing scripts check themselves against `origin/main` before they run
(`scripts/ktp_script_freshness.py`) and refuse from a stale checkout, so run them from a
current one.

**A fresh host, a test cluster or a LAN box takes a full deploy** of a built artifact set:

```bash
# Deploy everything to a cluster
make deploy-atlanta VERSION=20260127

# Deploy only plugins to all clusters
make deploy-plugins VERSION=20260127

# Deploy with LAN profile
python deploy/deploy.py --cluster <lan-box> --profile lan --version 20260127
```

### Provision New Server

```bash
# 1. Run as root on a fresh Ubuntu LTS install (the script accepts 22.04, 24.04 and 26.04;
#    the fleet runs 24.04)
sudo ./provision/provision-gameserver.sh

# 2. Switch to dodserver user and install LinuxGSM
su - dodserver
./provision/install-linuxgsm.sh <SERVER_IP>

# 3. Deploy KTP stack
#    The runnable script is gitignored (it carries credentials), so a fresh
#    clone starts from the tracked example:
cp provision/clone-ktp-stack.sh.example provision/clone-ktp-stack.sh
# Edit it to fill in credentials, then:
./provision/clone-ktp-stack.sh /path/to/artifacts/20260127
```

### Provision a LAN Box

For LAN events the primary path is the single-config orchestrator, which
provisions an all-in-one box (game servers + HLTV + stats + FastDL) in one run:

```bash
cd provision
cp lan-deploy.conf.example lan-deploy.conf   # set LAN_IP, ARTIFACTS_PATH, LIBSTEAM_API_PATH
./lan-deploy.sh
```

See [provision/LAN-DEPLOY.md](provision/LAN-DEPLOY.md) for the automated install,
and [docs/LAN_SETUP.md](docs/LAN_SETUP.md) for architecture, the day-of runbook,
and TeamSpeak/HLTV/stats setup. (TeamSpeak is a manual post-install step.)

---

## Repository Structure

```
KTPInfrastructure/
├── README.md                    # This file
├── Makefile                     # Build/deploy convenience targets
│
├── build/                       # Docker build system
│   ├── docker-compose.yml       # Orchestrates all builds
│   ├── .env.example             # Build configuration template
│   ├── base/Dockerfile          # Ubuntu 22.04 + GCC 32-bit
│   ├── rehlds/Dockerfile        # KTPReHLDS builder
│   ├── amxx/Dockerfile          # KTPAMXX builder
│   ├── reapi/Dockerfile         # KTPReAPI builder
│   ├── curl/Dockerfile          # KTPAmxxCurl builder
│   ├── plugins/Dockerfile       # Plugin compiler
│   └── bots/, lane-b/           # Bot-backed test-match images (CI only)
│
├── runtime/                     # Container image reproducing the production server layout
│
├── deploy/                      # Deployment automation
│   ├── deploy.py                # Main deployment script
│   ├── config.yaml.example      # Server inventory template
│   ├── .env.example             # Environment variables template
│   ├── requirements.txt         # Python dependencies
│   └── templates/               # Jinja2 config templates
│
├── provision/                   # Fresh server setup
│   ├── provision-gameserver.sh  # Ubuntu 22.04 game server setup
│   ├── provision-lan-dataserver.sh  # LAN data server (HLTV, stats, FastDL)
│   ├── lan-deploy.sh            # Single-config LAN orchestrator
│   ├── install-linuxgsm.sh      # LinuxGSM + DoD bootstrap
│   ├── clone-ktp-stack.sh.example  # Deploy KTP on LinuxGSM (copy → .sh, add creds)
│   └── expected-*.conf          # Declared host state the fleet drift audit compares against
│
├── config/                      # Mode-specific configs (*.example files committed)
│   ├── online/                  # Production: Discord, HLStatsX
│   │   ├── *.ini.example        # Templates (copy to *.ini and configure)
│   │   └── *.cfg.example        # Server config templates
│   ├── lan/                     # LAN: Local data server, no external services
│   └── analytics/, overviews/   # Inputs to the match-report pipeline
│
├── scripts/                     # Operational scripts
│   │                            # Credential-bearing ones ship as *.example only
│   │                            # — copy to the real name and fill in secrets.
│   ├── stage-wave.py            # Stage a deploy wave to the fleet (the standard path)
│   ├── ktp-wave-ledger.py       # Record of what was staged; reconciles it against the fleet
│   ├── ktp-verify-deploy.py     # Morning-after verification of a wave
│   ├── ktp_script_freshness.py  # Guard: fleet writers refuse to run from a stale checkout
│   ├── ktp-install              # Installs scripts onto a host and records them in a manifest
│   ├── hltv-api.py.example      # HLTV HTTP API
│   ├── hltv-restart-all.sh      # Scheduled HLTV restart (shipped as-is)
│   ├── hltv-demo-renamer.py     # Renames always-on HLTV recordings to match names
│   ├── ktp-scheduled-restart.sh.example # Scheduled game server restart
│   ├── ktp-backup.sh.example    # MySQL/config backup
│   ├── ktp-log-rotation.sh      # Log rotation (shipped as-is)
│   ├── hlstatsx-ingest-monitor.py # HLStatsX ingest reconciliation → Discord on a finding
│   ├── match_*.py, report_*.py  # Match analytics and automated match reports
│   └── ...                      # See scripts/README.md
│
├── monitoring/                  # Monitoring daemons + alerting
│   ├── ktp-server-monitor.py    # RCON stats poll + Discord alerting (data-server cron)
│   ├── crashreporter/           # gdb-wrapped core-dump → Discord embed (per game host)
│   ├── fleet-health/            # Per-host process-count heartbeat alerter
│   ├── monitor-guard/           # Skips the LinuxGSM monitor while the host's own link is down
│   └── fps_baselines/           # Fleet FPS snapshots for A/B comparisons
│
├── services/                    # Small long-running services
│   ├── ktp-nettest/             # Connection-test node for the league site
│   └── support-poller/          # Polls every instance and publishes fleet status
│
├── systemd/                     # Unit + timer files for data-server jobs
├── sql/                         # Schema and migrations for infrastructure-owned tables
├── ops/                         # Captured host state (cron inventory, data-server config)
│
├── tests/                       # Test infrastructure
│   ├── smoke/                   # Tier-1 smoke tests (CI)
│   ├── unit/, config_parse/, ops_config/  # Script and config tests (CI)
│   ├── e2e_stats/               # Stats pipeline replay tests
│   └── integration/             # Tier-2 integration suite (self-hosted runner
│                                #   boots a real hlds_linux with the fleet stack)
│
├── sites/                       # Web properties (see sites/README.md for where each is served)
│   ├── netcode/                 # Public netcode/config guide
│   ├── fastdl/                  # FastDL landing page
│   ├── lan-web/                 # LAN event web app
│   ├── support-web/             # Retired support site (its poller lives on in services/)
│   └── wsdod-lan-2026/          # WSDoD LAN 2026 site
│
├── artifacts/                   # Build output (gitignored)
│   └── {version}/
│       ├── engine/              # hlds_linux, engine_i486.so
│       ├── ktpamx/              # dlls/, modules/
│       └── plugins/             # *.amxx files
│
├── docs/
│   ├── BUILDING.md              # Build system documentation
│   ├── DEPLOYING.md             # Deployment guide
│   ├── LAN_SETUP.md             # LAN event setup
│   ├── netcode/                 # Netcode research + player config guides
│   ├── runbooks/                # Operational runbooks
│   └── ...                      # See Documentation below
│
└── (repo root, gitignored — hold IPs/credentials, not shipped)
    ├── infrastructure.md        # Complete infrastructure reference
    ├── ktp_gameserver_setup.md  # Game server setup guide
    └── ktp_dataserver_setup.md  # Data server setup guide
```

---

## Documentation

### Build & Deploy Guides
| Document | Description |
|----------|-------------|
| [DEPLOYMENT_TARGETS.md](docs/DEPLOYMENT_TARGETS.md) | **Start here** — distinguishes canonical production/LAN paths from dev conveniences |
| [BUILDING.md](docs/BUILDING.md) | Docker build system, component builds |
| [DEPLOYING.md](docs/DEPLOYING.md) | Deployment to production/test clusters |
| [RELEASE_CHECKLISTS.md](docs/RELEASE_CHECKLISTS.md) | Per-component release and wave checklists |
| [DEPLOY_MANIFEST.md](docs/DEPLOY_MANIFEST.md) | How installed scripts are recorded on a host |
| [scripts/README.md](scripts/README.md) | Every operational script, including the wave tooling |
| [provision/LAN-DEPLOY.md](provision/LAN-DEPLOY.md) | **LAN install** — automated all-in-one orchestrator (`lan-deploy.sh`) |
| [LAN_SETUP.md](docs/LAN_SETUP.md) | LAN operations — architecture, day-of runbook, TeamSpeak/HLTV/stats |

### Stack Reference
| Document | Description |
|----------|-------------|
| [TECHNICAL_GUIDE.md](docs/TECHNICAL_GUIDE.md) | Full-stack architecture and component reference |
| [DEVELOPMENT_HISTORY.md](docs/DEVELOPMENT_HISTORY.md) | Month-by-month development timeline + ADRs |
| [SERVER_SETUP.md](docs/SERVER_SETUP.md) | Kernel, network and service settings for a game host |
| [LINUXGSM.md](docs/LINUXGSM.md) | Multi-instance LinuxGSM layout and its known bugs |
| [docs/netcode/](docs/netcode/) | Netcode research and player config guidance |

### Infrastructure Reference (Private - gitignored)
These files contain server IPs and credentials. Create your own copies:

| Document | Description |
|----------|-------------|
| `infrastructure.md` | Complete infrastructure reference |
| `ktp_gameserver_setup.md` | Manual game server setup |
| `ktp_dataserver_setup.md` | Data server setup |

---

## Scripts

Scripts marked **(example)** carry credentials and are gitignored — the repo ships
only `<name>.example`. Copy it to the real filename and fill in secrets before
deploying. The rest ship ready to run.

### Game Server Scripts

| Script | Ships as | Deploy To | Description |
|--------|----------|-----------|-------------|
| `ktp-scheduled-restart.sh` | **(example)** | `~/` on game servers | Nightly restart with Discord notification |
| `ktp-log-rotation.sh` | as-is | `~/` on game servers | AMXX + LinuxGSM logs: compress >30 days, delete >60 days (not HLDS game logs) |

### Data Server Scripts

| Script | Ships as | Deploy To | Description |
|--------|----------|-----------|-------------|
| `hltv-api.py` | **(example)** | `/home/hltvserver/` | HTTP API for HLTV control |
| `hltv-restart-all.sh` | as-is | `/usr/local/bin/` | Scheduled HLTV restart |
| `ktp-backup.sh` | **(example)** | `/opt/` | MySQL + config backup |
| `ktp-organize-hltv-demos.sh` | **(example)** | `/usr/local/bin/` | Organize demos by match |

---

### Fleet Deploy Scripts

Run from a workstation or the data server, never installed on game hosts.

| Script | Description |
|--------|-------------|
| `stage-wave.py` | Stage `.new` binaries to every instance behind the attribution and md5 gates |
| `ktp-wave-ledger.py` | Record a wave, then reconcile the record against what the fleet runs |
| `ktp-verify-deploy.py` | Verify a wave after the nightly swap |
| `ktp-deploy.py` | Shared entry point to the two above on the data server |
| `deploy-to-fleet.py` | The underlying per-instance push that `stage-wave.py` wraps |
| `sync-runner-stack.py` | Bring the Tier-2 test runner back in line with the fleet after a wave |

---

## Scheduled Tasks

All times are **ET (America/New_York)**. This table is a summary; the captured crontabs under
[ops/cron-inventory/](ops/cron-inventory/) are the reference, each with its own capture date.

### Game Servers (all five hosts)

| Schedule | Script | Description |
|----------|--------|-------------|
| Every minute | LinuxGSM monitor | Auto-restart crashed servers |
| Every minute | `ktp-fleet-health.sh` | Process-count heartbeat → Discord on degrade/recover |
| Daily 3:00 AM | `ktp-scheduled-restart.sh` | Nightly restart + staged `.new` binary swap + Discord |
| Sunday 4:00 AM | `ktp-log-rotation.sh` | Rotate AMXX + LinuxGSM logs (60-day window; not installed yet) |

### Data Server

| Schedule | Script | Description |
|----------|--------|-------------|
| Daily 3:00 AM & 11:00 AM | `hltv-restart-all.sh` | HLTV restart + per-instance post-restart verify + Discord |
| Sunday 3:00 AM | `ktp-backup.sh` | MySQL + config backup |
| Every 30 min | HLTV demo cleanup | Sweep raw `auto_*.dem` churn (always-on recording) |
| Continuous | `hltv-demo-renamer` | Rename auto-recorded demos to canonical match names |
| Every 5 min | Telemetry aggregation | Engine profiler/spike lines → MySQL |
| Daily | `ktp-perf-rollup` | FPS + spike digests vs baselines → Discord |
| Every 6 h | Tier-2 heartbeat + stack-drift check | Test-runner liveness + fleet-parity tripwire |
| Daily 3:30 AM, and Mon 10:00 AM | `ktp-soak-verify` | Post-restart and post-match-day checks that the fleet is on the expected builds |
| Hourly | `ktp-data-server-health.sh` | Alerts on work not being done, not merely on a process being down |
| Daily | `ktp-fastdl-indexes.py` | Regenerates the FastDL landing page and the demo archive indexes |
| Weekly (GitHub workflow, not a cron) | Fleet drift audit (`fleet-audit.yml`) | Live state vs declarative expected-state files |

---

## KTP Stack

Game servers run the custom KTP stack (no Metamod required):

```
serverfiles/
├── hlds_linux               # KTP-ReHLDS executable
├── engine_i486.so           # KTP-ReHLDS engine
├── libsteam_api.so          # KTP Steam API (76KB - NOT stock!)
├── dod/addons/extensions.ini # Extension loader config (NOT rehlds/ — the engine only reads it from the game dir)
└── dod/addons/ktpamx/       # KTPAMXX installation
    ├── dlls/                # ktpamx_i386.so
    ├── modules/             # dodx, reapi, curl modules
    ├── plugins/             # KTPMatchHandler.amxx, etc.
    └── configs/             # Plugin configurations
```

---

## Related Projects

| Project | Description |
|---------|-------------|
| [KTP-ReHLDS](https://github.com/afraznein/KTP-ReHLDS) | Custom ReHLDS (game engine) |
| [KTPAMXX](https://github.com/afraznein/KTPAMXX) | Custom AMX Mod X fork (scripting platform) and the DODX module |
| [KTP-ReAPI](https://github.com/afraznein/KTP-ReAPI) | ReAPI fork for extension mode |
| [KTPAMXXCurl](https://github.com/afraznein/KTPAMXXCurl) | Non-blocking HTTP module |
| [KTPMatchHandler](https://github.com/afraznein/KTPMatchHandler) | Competitive match management |
| [KTPHLStatsX](https://github.com/afraznein/KTPHLStatsX) | Match-based stats tracking |
| [KTPFileDistributor](https://github.com/afraznein/KTPFileDistributor) | Pushes config and map files to every instance |
| [KTPDiscordRelay](https://github.com/afraznein/KTPDiscordRelay) | Cloud Run webhook proxy |

---

## License

MIT License - See [LICENSE](LICENSE) file for details.

---

## Author

**Nein_**
- GitHub: [@afraznein](https://github.com/afraznein)
- Project: KTP Competitive Infrastructure
