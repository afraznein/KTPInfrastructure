# KTP Deployment Guide

This document describes how to deploy KTP components to production and test servers.

For the August 2026 stats-capture, match-type, and analytics-retention release,
use the ordered
[stats and retention production runbook](STATS_RETENTION_PRODUCTION_DEPLOY.md).

## Prerequisites

- Built artifacts (see [BUILDING.md](BUILDING.md))
- Python 3.8+ with `paramiko`
- SSH access to target servers

## How the fleet is deployed

The production fleet takes a **staged wave**. An artifact is pushed to every
instance as `<file>.new` and swaps in at the 03:00 ET nightly restart; nothing
restarts a server mid-day and nothing overwrites a live binary.

`scripts/stage-wave.py` is the standard entry point. It refuses to stack onto a
leftover `.new`, refuses an artifact whose md5 is not the reviewed one
(`--expect NAME=MD5`), can pull the outgoing live build first (`--pull-live DIR`;
the fleet keeps no rollback copies), verifies the stage on every instance and
records the wave in the ledger that `scripts/ktp-wave-ledger.py` reconciles the
morning after. The full checklist is
[RELEASE_CHECKLISTS.md](RELEASE_CHECKLISTS.md); script detail is in
[scripts/README.md](../scripts/README.md).

```bash
# From a detached worktree at origin/main. KTP_HOSTS_DIR is the directory that
# holds ktp_hosts.py, which is not in this repo.
git fetch origin && git worktree add --detach <worktree> origin/main && cd <worktree>
export KTP_HOSTS_DIR=<project root>

# is the fleet clean to stage into?
python scripts/run-fleet-script.py stage-wave.py --preflight-only

# stage: --expect is the reviewed md5, --base the commit it was built from,
# --pull-live saves the outgoing build (the fleet keeps no copy)
python scripts/run-fleet-script.py stage-wave.py --pull-live <rollback dir> \
    -f <path>/KTPMatchHandler.amxx --expect KTPMatchHandler.amxx=<md5> \
    --base KTPMatchHandler.amxx=afraznein/KTPMatchHandler@<sha>

# the morning after
python scripts/run-fleet-script.py ktp-verify-deploy.py --check-runtime
```

The fleet-writing scripts check themselves against `origin/main` before they run
(`scripts/ktp_script_freshness.py`) and refuse from a stale checkout, so run them
from a current one.

> The old full-deploy tool, `deploy/deploy.py`, and the `make deploy*` targets
> that wrapped it are retired. It reported success when nothing was deployed and
> bypassed the md5 pins and the wave ledger. `make deploy` now prints where the
> wave tooling is and exits non-zero.

A LAN box is set up with `provision/lan-deploy.sh`; see
[provision/LAN-DEPLOY.md](../provision/LAN-DEPLOY.md) and [LAN_SETUP.md](LAN_SETUP.md).

Branch promotion policy and current preprod gate status are documented in
[handover/PREPROD_BRANCHING.md](handover/PREPROD_BRANCHING.md). A preprod
branch is an integration gate, not permission to deploy its artifacts to a
persistent fleet server.

## Component Deployment

### Engine

Lives in each server instance's `serverfiles/` directory:

| File | Destination | Permissions |
|------|-------------|-------------|
| `hlds_linux` | `serverfiles/hlds_linux` | 755 |
| `engine_i486.so` | `serverfiles/engine_i486.so` | 755 |

### KTPAMXX

Lives in `serverfiles/dod/addons/ktpamx/`:

| File | Destination | Permissions |
|------|-------------|-------------|
| `ktpamx_i386.so` | `dlls/ktpamx_i386.so` | 755 |
| `dodx_ktp_i386.so` | `modules/dodx_ktp_i386.so` | 755 |
| `fun_ktp_i386.so` | `modules/fun_ktp_i386.so` | 755 |
| `engine_ktp_i386.so` | `modules/engine_ktp_i386.so` | 755 |
| `fakemeta_ktp_i386.so` | `modules/fakemeta_ktp_i386.so` | 755 |
| `reapi_ktp_i386.so` | `modules/reapi_ktp_i386.so` | 755 |
| `amxxcurl_ktp_i386.so` | `modules/amxxcurl_ktp_i386.so` | 755 |

### Plugins

Lives in `serverfiles/dod/addons/ktpamx/plugins/`:

| File | Destination |
|------|-------------|
| `KTPMatchHandler.amxx` | `plugins/KTPMatchHandler.amxx` |
| `KTPHLTVRecorder.amxx` | `plugins/KTPHLTVRecorder.amxx` |
| `ktp_cvar.amxx` | `plugins/ktp_cvar.amxx` |
| `ktp_file.amxx` | `plugins/ktp_file.amxx` |
| `KTPAdminAudit.amxx` | `plugins/KTPAdminAudit.amxx` |
| `KTPGrenadeLoadout.amxx` | `plugins/KTPGrenadeLoadout.amxx` |
| `KTPGrenadeDamage.amxx` | `plugins/KTPGrenadeDamage.amxx` |
| `KTPPracticeMode.amxx` | `plugins/KTPPracticeMode.amxx` |

## Rollback

The fleet keeps no rollback copies: the nightly swap is a plain move and nothing
backs up the outgoing file. Pull the live artifact off a host **before** staging
(`stage-wave.py --pull-live DIR`) and record its md5 as the rollback pin. Rolling
back is staging that pinned artifact as the next wave.

## Configuration Profiles

`config/online/` holds the production templates and `config/lan/` the LAN ones;
see [config/README.md](../config/README.md). Per-instance config files are not
pushed by any deploy tool here.

## Adding New Servers

### 1. Provision and install the stack

Provision the host (below), install the KTP stack, and stage subsequent changes
with `stage-wave.py` like any other host.

### 2. Configure FileDistributor SSH Key (Required)

The FileDistributor service on the data server needs SSH access to deploy files (maps, plugins, configs) to the new server.

**On the data server:**

⚠️ Take the key path from the `privateKeyPath` field of `/opt/ktp-file-distributor/servers.json`;
never copy one from a doc. The key has moved and been rotated before, and a host set up from a
stale path silently receives no distributed files.

```bash
KEY=<privateKeyPath from servers.json>
# Copy the FileDistributor SSH key to the new game server
ssh-copy-id -i "$KEY.pub" dodserver@<NEW_SERVER_IP>

# Test the connection
ssh -i "$KEY" dodserver@<NEW_SERVER_IP> "echo 'FileDistributor access OK'"
```

**Verify:** Distribute a test file through FileDistributor. All servers should show successful uploads.

### 3. Add to FileDistributor servers.json

Edit `/opt/ktp-file-distributor/servers.json` on the data server to add entries for the new server instances:

```json
{
  "name": "KTP - NewCluster 1",
  "host": "192.168.1.100",
  "port": 22,
  "username": "dodserver",
  "privateKeyPath": "<same value as the existing entries>",
  "remoteBasePath": "/home/dodserver/dod-27015/serverfiles/dod",
  "enabled": true
}
```

Repeat for each instance (ports 27015-27019; 27015-27018 on a four-instance host).

## New Server Provisioning

When deploying to a new bare metal server, use the provisioning script to configure performance optimizations.

### Provisioning Steps

```bash
# 1. SSH to new server as root
ssh root@<NEW_SERVER_IP>

# 2. Clone the repo and run the provisioning script from it. It installs the
#    CPU-pinning template and the fleet-health alerter from the rest of the
#    tree, so a lone downloaded copy refuses to start.
git clone https://github.com/afraznein/KTPInfrastructure.git
sudo ./KTPInfrastructure/provision/provision-gameserver.sh -y

# 3. Reboot to activate lowlatency kernel
sudo reboot

# 4. Continue with LinuxGSM and KTP stack deployment
```

### Performance Optimizations Applied by Provisioning

The provisioning script applies these optimizations automatically:

| Optimization | Value | Purpose |
|--------------|-------|---------|
| **Kernel** | lowlatency | Full preemption (on 24.04 the generic kernel is also 1000Hz; the difference is preemption) |
| **CPU Governor** | performance | No frequency scaling delays |
| **C-States** | all disabled (`max_cstate=0`) | No 59-80µs wake latency |
| **NMI Watchdog** | disabled | Eliminates watchdog micro-stutters |
| **UDP Buffers** | 25MB | Prevents packet drops under load |
| **tcp_low_latency** | 1 | Minor TCP latency improvement |
| **busy_poll / busy_read** | 100 | Reduced network latency |
| **File Descriptors** | 65535 | Prevents "too many open files" |
| **fail2ban** | enabled | SSH brute force protection |

### Manual Performance Tuning

If you need to apply optimizations to an existing server:

```bash
# Set CPU governor to performance
for gov in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
    echo performance | sudo tee $gov
done

# Disable all C-states (what provisioning does)
for state in /sys/devices/system/cpu/cpu*/cpuidle/state*/disable; do
    echo 1 | sudo tee $state 2>/dev/null
done

# Disable NMI watchdog
sudo sysctl -w kernel.nmi_watchdog=0

# Apply network tuning
sudo sysctl -w net.ipv4.tcp_low_latency=1
sudo sysctl -w net.core.busy_read=100
sudo sysctl -w net.core.busy_poll=100
# Runtime only: persist in /etc/sysctl.d/98-ktp-network.conf (see SERVER_SETUP.md)
```

### Verifying Performance Settings

```bash
# Check CPU governor
cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort | uniq -c

# Check C-states (should show DISABLED for every state)
for state in /sys/devices/system/cpu/cpu0/cpuidle/state*; do
    name=$(cat $state/name)
    disabled=$(cat $state/disable 2>/dev/null)
    [ "$disabled" = "1" ] && echo "$name: DISABLED" || echo "$name: enabled"
done

# Check sysctls
sysctl kernel.nmi_watchdog net.ipv4.tcp_low_latency net.core.busy_read net.core.busy_poll
```

## Critical Post-Deployment Fixes

These fixes MUST be applied before enabling monitor cron jobs.

### LinuxGSM Monitor Old-Type Session Bug (HIGH PRIORITY)

**Problem:** LinuxGSM's `command_monitor.sh` has a bug where "old type tmux session" detection uses substring matching that falsely matches NEW-style sessions. This causes random server restarts during matches.

**Symptoms:**
- Servers randomly restart during active matches
- Monitor log shows: `ERROR: Checking session: PIDS with old type tmux session are running`
- Console logs show `quit` command with no RCON source

**Diagnosis:**
```bash
grep -i 'old type\|error' ~/log/monitor.log | tail -20
```

**Fix (REQUIRED before enabling monitor cron):** see [LINUXGSM.md](LINUXGSM.md) § *Correct repair*,
and use that. Do **not** use the line-range `sed` this section used to carry:

- The range is version-specific. `203,212` was right for the LinuxGSM shipped in January 2026;
  on **v26.2.0** it lands one block earlier, swallows the opening `if` of the duplicate-PID check
  and leaves a file that does not parse — which is how the 2026-07-31 LAN incident happened, when
  *repairing that syntax* re-armed the check and it `pkill`ed a live server 13 times mid-match.
- It only disables the old-type check. **Two sibling `pkill` branches sit immediately above it**
  ("identical tmux sessions", "same session and socket names") and the range never touched them.
  They are live on all 24 fleet instances today.

The canonical repair neutralises all three **conditions** (`if false; then`) instead of commenting
a line range, so the file stays syntactically whole and the genuine dead-server branch still works.
`provision/install-linuxgsm.sh` and `provision/clone-ktp-stack.sh.example` already apply that version, so new deployments are correct.

**Verification:**
```bash
# Check patch applied
grep -n "KTP-DISABLED" ~/dod-27015/lgsm/modules/command_monitor.sh | head -5
```

**IMPORTANT:** This patch must be reapplied after any `./dodserver update-lgsm` command, as LinuxGSM overwrites the modules.

**Automation:** `install-linuxgsm.sh` and `clone-ktp-stack.sh` (section 9) apply it during deployment and revert it if the result does not parse. No manual action needed for new deployments.

**After LinuxGSM Updates:** if you run `./dodserver update-lgsm`, you MUST reapply the patch —
LinuxGSM overwrites the module. Reapply with the repair in [LINUXGSM.md](LINUXGSM.md), then confirm the
file still parses (`bash -n`), because a marker grep only proves something was written and a valid
file with armed checks is the worst of the outcomes.

---

## Troubleshooting

### Connection Refused

- Verify SSH access: `ssh dodserver@<host>`
- Check firewall rules on the server
- Verify the host the script resolved (it prints it before connecting)

### Permission Denied

- Verify the credential the script resolved (see the credentials notes in `scripts/README.md`)
- Check that the user has write access to server directories

### File Not Found

- Ensure artifacts exist: `ls artifacts/20260127/`
- Build first: `make build VERSION=20260127`

### Servers Not Loading New Files

A staged `<file>.new` activates at the 03:00 ET nightly restart, which is the
only activation path: a map change does not reload plugins. Check the stage with
`ls` for the `.new` beside the live file. Restarting a server early disconnects
every player and needs the operator's go.

### Verify Plugin Loading

Check console logs after restart:

```bash
ssh dodserver@host "tail -50 ~/dod-27015/log/console/*.log | grep -iE '(ktpamx|loaded|error)'"
```

Expected output:
```
[KTPAMX] Loaded plugin KTPMatchHandler.amxx
[KTPAMX] Loaded plugin ktp_cvar.amxx
...
```

### Investigating Lag Reports

When players report lag, check these in order:

**1. Server-side metrics (SSH to game server):**

```bash
# CPU steal (should be 0% on bare metal)
vmstat 1 3 | tail -1 | awk '{print "CPU Steal:", $16"%"}'

# Memory
free -h | head -2

# UDP buffer errors (should be 0)
cat /proc/net/snmp | grep "Udp:" | tail -1 | awk '{print "RcvbufErrors:", $6}'

# Load average
uptime
```

**2. Network health:**

```bash
# Packet loss to upstream
ping -c 10 8.8.8.8

# Interface errors -- read `errors`, and do NOT read `dropped` as game-packet loss
ip -s link show | grep -E 'errors|dropped'

# Current bandwidth usage
cat /sys/class/net/*/statistics/rx_bytes; sleep 5; cat /sys/class/net/*/statistics/rx_bytes
```

> **`dropped` in `ip -s link` / `/proc/net/dev` is not lost game traffic on the baremetals.** The
> hardware counters are the ones that mean loss (`ethtool -S <iface>`: `rx_missed_errors`,
> `rx_no_buffer_count`, `rx_crc_errors`, `rx_fifo_errors`) and they read 0. Sampled twice 30 minutes
> apart on 2026-10-10, three of the five game hosts dropped an **identical absolute count** in the
> window while carrying very different traffic — a fixed-rate stream of frames the stack discards, not
> loss. A per-million rate computed from the cumulative total therefore just reports which host
> receives fewer packets: it read roughly 2x higher on the quietest host than on the busiest one with
> the same absolute drip. **Sample twice and compare absolute deltas plus the hardware counters.**

**3. If server metrics are healthy:**

The lag is likely upstream/network-related:
- Player's ISP issues
- Routing path congestion
- Datacenter peering issues (not visible from inside the server)
- Geographic distance (East Coast players to West Coast server)

**4. Historical/telemetry investigation:**

> Netdata was DISABLED fleet-wide 2026-07-02 (go.d.plugin was itself a jitter
> source) — `:19999` and Netdata Cloud are dead ends mid-incident. Use:
- `[KTP_PROFILE]`/`[KTP_SPIKE_IO]` engine telemetry in the instance console
  logs (spike fingerprints roll up daily via `ktp-spike-digest`)
- The perf-rollup Discord embeds (fps baseline deviations per instance)
- `journalctl` on the data server for service-side anomalies
- Ad-hoc: `uptime`, `/proc/net/snmp` UDP counters — **RcvbufErrors is `awk` field `$6`** (`$1` is the `Udp:` label, `$5` is `OutDatagrams` and reads in the billions on a healthy host)

**Key insight:** If ALL players experience lag simultaneously, it's likely upstream (datacenter/provider network). If only some players lag, it's routing/ISP-specific.
