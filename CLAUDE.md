# KTPInfrastructure

Provisioning, deployment tools, monitoring, stats jobs and web pages for the KTP Day of Defeat
servers. **The servers are in production with active players, and this repository is public.**

Start with [README.md](README.md) for what is where and [CONTRIBUTING.md](CONTRIBUTING.md) for how
to work here. This file holds only what is easy to get wrong.

## Rules that prevent real damage

- **Never restart or stop a game server without the operator's explicit permission, each time.**
  That covers LinuxGSM control commands and every restart script here. Editing or deploying a file
  is not permission to restart.
- **A binary reaches the fleet as a staged wave**: `scripts/stage-wave.py` uploads `<file>.new` and
  the nightly restart swaps it in. Never overwrite a live file.
- **The fleet keeps no rollback copies.** Save the outgoing build with `--pull-live` first.
- **Identity is the md5, never a version string or a console banner.** Do not rebuild an artifact
  after its md5 was reviewed.
- **Run fleet scripts from a checkout that matches `origin/main`.** The Python ones refuse
  otherwise. Shell scripts have no such check, so compare them with `origin/main` yourself.
- **An override flag records a decision the operator made.** Do not add one to get past a refusal.
- **Never commit an address, password, key, webhook URL or player identifier.** Scripts that need
  a secret ship as `*.example`, and the filled-in copy is gitignored. A pushed secret must be
  rotated; deleting it is not enough.
- **Some files under `scripts/` are installed on hosts.** Merging does not update those copies. See
  [docs/LIVE_SCRIPT_INVENTORY.md](docs/LIVE_SCRIPT_INVENTORY.md), and say in the PR what must be
  installed.
- **SSH code uses `scripts/ktp_hostkeys.py`** for the host-key check. Do not accept unknown keys.

## Layout

| Path | Holds |
|---|---|
| `build/`, `runtime/` | Docker builds of the server stack, and the container that runs it |
| `provision/` | Setup of a new game host or LAN box, and the state the fleet audit expects |
| `config/` | Server config templates; `online/` is the league, `lan/` is events |
| `scripts/` | Fleet tools, cron jobs and match reports ([scripts/README.md](scripts/README.md)) |
| `monitoring/`, `systemd/`, `ops/` | Alerting, unit files, captured host state |
| `services/`, `sites/` | Small services and web pages |
| `sql/` | Schema and migrations this repo owns |
| `tests/` | `unit/`, `config_parse/`, `ops_config/` and `smoke/` run in CI; `integration/` boots a real server |

## Tests

```bash
python -m pip install pytest "jsonschema>=4.18" paramiko openskill
python -m pytest tests/config_parse/ tests/smoke/test_parse.py tests/smoke/test_asserts.py \
    tests/smoke/test_gate_attribution.py tests/ops_config/ tests/unit/
```

- `.github/workflows/config-tests.yml` is the authority on what CI runs and on pinned versions.
- Use Linux or WSL. Some tests skip on Windows, and some fail there on Git Bash's `md5sum` output.
- Tests never reach a host. Fleet scripts run against `tests/unit/fake_fleet.py`.
- A bug fix needs a test that fails on the old code.

## Changes

- Work on a branch and open a PR to `main`. The PR body needs a `Coordination-Workstream: <slug>`
  line; `maintenance` is right for upkeep.
- Changelog text goes in a new file under [changelog.d/](changelog.d/README.md), never in
  `CHANGELOG.md`.
- Keep each file's line endings. Files copied to Linux hosts are LF.
- Comments explain why, in a line or two. No dates, counts or ticket numbers.

## Read before touching

- Deploying: [docs/DEPLOYING.md](docs/DEPLOYING.md), [docs/RELEASE_CHECKLISTS.md](docs/RELEASE_CHECKLISTS.md)
- The nightly restart script: [docs/runbooks/SCHEDULED_RESTART_LINEAGES.md](docs/runbooks/SCHEDULED_RESTART_LINEAGES.md)
- LAN events: [docs/LAN_SETUP.md](docs/LAN_SETUP.md)
- Reading a live host: [docs/runbooks/LIVE_HOST_PROBE_TRAPS.md](docs/runbooks/LIVE_HOST_PROBE_TRAPS.md)
