# hltv-demo-renamer

Match-window-driven renamer for the always-on HLTV recording pipeline.

## Pipeline position

```
HLTV cfg `record auto_<friendly>`        produces: auto_atl1-2604292104-dod_anzio.dem
        ↓
hltv-demo-renamer.service (THIS)         produces: ktp_1777498304-ATL1_h1-2604292104-dod_anzio.dem
        ↓
ktp-organize-hltv-demos.sh @ 04:00 ET    moves to: demos/ATL1/ktp/ktp_1777498304-ATL1_h1-2604292104-dod_anzio.dem
        ↓
public portal at https://fastdl.ktpdod.com/demos/
        ↓
ktp-demo-retention.sh @ 04:30 ET         deletes per-tier age (draft 180d, 12man/scrim 30d; ktp kept permanently)
ktp-demo-cleanup-auto.sh every 30 min    sweeps unmatched root-level auto-*.dem >6h (retuned 2026-05-03; refuses to run while the renamer service is down)
```

## How it works

1. The service tails each game host's amxx log file (`L<YYYYMMDD>.log`) over SSH for `[KTP HLTV] MATCH_WINDOW_OPEN` / `MATCH_WINDOW_CLOSE` lines emitted by KTPHLTVRecorder v1.7.0+.
2. In-memory state tracks open match windows keyed by `(hltv_port, match_id, half)`. h1's effective close is h2's open; h2's close is the actual `MATCH_WINDOW_CLOSE`.
3. On each closed window, scans `/home/hltvserver/hlds/dod/` for `auto_<friendly>-*.dem` files whose mtime falls inside the window (with 90s padding either side).
4. Renames each matched file in place to the canonical format the existing 4 AM organizer recognizes:
   ```
   <matchtype>_<match_id>-<UPPER_FRIENDLY>(_<half>)?-<hltv_ts>-<map>.dem
   ```
   `-<UPPER_FRIENDLY>` is appended only when the match id does not already end in a fleet alias. KTPMatchHandler bakes its server's alias into the id (`1777498304-ATL1`), so the usual result is `ktp_1777498304-ATL1_h1-...`. A pickup whose 2nd half was moved to another server (KTPMatchHandler 0.10.200+) keeps the first server's id, so its h2 recorded on, say, DAL2 is named `12man_1777498304-ATL1_h2-...` and is filed beside its h1 under ATL1.
5. Multi-segment matches (HLTV source-reconnect mid-half) get `_part2`, `_part3` ... appended.

## Install

```bash
# On data server as root:
cd /tmp
git clone https://github.com/afraznein/KTPInfrastructure.git
cd KTPInfrastructure/scripts
./install-hltv-demo-renamer.sh
systemctl enable --now hltv-demo-renamer
journalctl -u hltv-demo-renamer -f
```

## Operations

**Dry-run (logs renames without performing them):**
```bash
systemctl stop hltv-demo-renamer
sudo /usr/local/bin/hltv-demo-renamer.py --dry-run
# Ctrl+C when done; restart the service.
systemctl start hltv-demo-renamer
```

**Reset state (forget all open windows and log offsets — reprocess current day):**
```bash
systemctl stop hltv-demo-renamer
rm /var/lib/hltv-demo-renamer/state.json
systemctl start hltv-demo-renamer
```

**Manual rename for a known mtime + match:**
You can craft a synthetic `MATCH_WINDOW_OPEN`/`CLOSE` log line and append it to a game host's amxx log to trigger a rename. The renamer parses by content, not by filename — adding lines to any monitored log will trigger ingestion on the next 30s poll.

**Cleanup orphan auto-*.dem manually:**
```bash
DRY_RUN=1 /usr/local/bin/ktp-demo-cleanup-auto.sh   # preview
/usr/local/bin/ktp-demo-cleanup-auto.sh             # actually delete
```

## Hard prerequisites

- KTPHLTVRecorder v1.7.0+ deployed fleet-wide and active. Earlier plugin versions don't emit `MATCH_WINDOW_OPEN` / `CLOSE` log lines.
- HLTV cfgs include `record auto_<friendly>` (e.g., `record auto_atl1` in `hltv-27020.cfg`).
- Per-game-server `hltv_recorder.ini` has `hltv_friendly = <UPPER_ALIAS>` for accurate plugin chat (renamer doesn't depend on this — it derives friendly from `hltv_port`).

## Friendly-alias mapping

| HLTV port | Friendly |
|-----------|----------|
| 27020-27024 | ATL1-ATL5 |
| 27025-27029 | DAL1-DAL5 |
| 27030-27034 | DEN1-DEN5 |
| 27035-27039 | NY1-NY5   |
| 27040-27043 | CHI1-CHI4 (the CHI5 instance and its HLTV pair were removed 2026-07) |

## OT handling

The existing organizer regex (`(_h[12])?`) only recognizes `_h1` and `_h2` half markers — `_ot1`, `_ot2`, etc. would break the regex and OT demos would never auto-organize. The renamer strips the half marker for any half that isn't `h1` or `h2`. OT rounds remain distinguishable by their `<hltv_ts>` segment (each OT source-rotate gets a fresh timestamp).

Output for a 1st-OT-round ktp match:
- Source: `auto_ny2-2604292233-dod_anzio.dem`
- Renamed: `ktpot_1777498304-NY2-2604292233-dod_anzio.dem` (no half marker)
- Lands in: `demos/NY2/ktpot/`

If the future organizer adds `(_h[12]|_ot[1-9])?` support, drop the strip and OT round numbers will be preserved in filenames automatically.

## Failure modes

- **Game host SSH unreachable** — that host's logs aren't read this poll cycle. Resumes when SSH recovers. If down >4h, in-progress matches' windows get abandoned: each flushes the recording that was live at its open (see *Match cancelled or force-reset* below), and anything else at root is left to **the cleanup sweep, which deletes root auto-*.dem at >6h (every 30 min)**, so rescue anything you care about promptly; the cleanup's renamer-active interlock does NOT protect this case (the renamer is up, the game host isn't).
- **Plugin doesn't emit MATCH_WINDOW_OPEN/CLOSE** — renamer no-ops; auto-*.dem files accumulate at root and are swept at >6h (30-min cadence). There is NO multi-day grace to manually `mv` demos — the pre-2026-05-03 7-day/daily numbers this section used to cite are long retired.
- **Match cancelled or force-reset (no `MATCH_WINDOW_CLOSE`)** — the plugin sends CLOSE only at match end, so a cancelled second half or a `.forcereset` leaves the window open. The renamer used to drop such a window at the 4h abandon and the demo was swept unrenamed at 6h; between 2026-09-03 and 2026-09-10 that lost six halves, three of them real play. Now:
  1. When a *different* match opens on the same HLTV port, that OPEN bounds the orphaned window (`Orphaned window` WARNING) and it is renamed through the normal path — except that a candidate whose last write runs past the bound is the later match's recording and is never taken, even as the only candidate. A false start re-generated under a new `match_id` (e.g. `1789004811-DAL1` → `1789005000-DAL1`) therefore claims nothing.
  2. If nothing opens on that port within 4h, the window is force-flushed with only the recording that was live at its open (`Abandoning stale window` WARNING), so idle play recorded after the cancel is not labelled as the match.

  Both name the file with no half marker (`<type>_<match_id>-<ts>-<map>.dem`), which the organizer's `(_h[12])?` accepts. `ktp-soak-verify` flags both lines.
- **Window closed with no candidate file** — logged at WARNING (`closed but no matching auto-* files`). It is the renamer's closest signal to a proxy that was not recording (e.g. up and bound but not connected to its game server). The renamer has no alert path of its own; `ktp-soak-verify` counts these.
- **Rename target already exists** — skipped with warning; no overwrite. Manual operator intervention required.
- **Wedged SSH session (silent, and the one that has actually bitten)** — paramiko's `timeout`/`banner_timeout`/`auth_timeout` cover the handshake only. Past it, a half-open TCP connection blocks the single-threaded poll loop indefinitely at ~0 CPU. On 2026-08-25 this stalled the service for 53h; `systemctl is-active` read `active` the whole time, so `Restart=on-failure` and `OnFailure=` never fired, and every match demo across 08-25/08-26 (23 halves, ~8,400 frags/day of real play) was purged unrenamed by the 6h cleanup sweep. Three guards now cover it: an SSH keepalive, a per-operation SFTP timeout that drops the session rather than reusing a corpse, and a `WatchdogSec=600` heartbeat that lets systemd kill and restart a loop that stops completing cycles. `ktp-data-server-health.sh` independently reports `hltv-demo-renamer=wedged` when `state.json` stops being rewritten.
  ⚠️ **`socket.timeout` subclasses `OSError`, and `IOError is OSError`** — so the timeout handler MUST stay above the `except (FileNotFoundError, IOError)` clause, or a wedged session is filed as "log absent" and the port is skipped silently forever.
- **Active but not reading (the residual gap the wedge fix does NOT cover)** — the poll loop can iterate happily while every SSH session fails. That rewrites `state.json` on schedule, so a `WatchdogSec` heartbeat, an mtime freshness check and the cleanup interlock all read healthy — while no `MATCH_WINDOW` is ever seen and every match demo ages out unrenamed. **Liveness is not reading.** `state.json` therefore carries `last_read_ok`, a per-host stamp of the last poll that got all the way through that host's ports; `ktp-data-server-health.sh` reports `hltv-demo-renamer-read=<REGION>` per silent host, and `ktp-demo-cleanup-auto.sh` refuses to sweep unless every host is fresh.
  ⚠️ **A torn transport raises `EOFError` or `SSHException`, NEITHER of which is an `OSError`** — so neither the timeout clause nor the old broad `IOError` clause caught them, and because `_connect()` returns early while `self._ssh` is set, the dead session was reused on every later poll forever. Conversely `ConnectionResetError` **is** an `OSError` and was being filed as "log absent" and skipped silently. The stat handler is now ordered `socket.timeout` → `FileNotFoundError` → broad, and anything outside the benign case drops the session.
- **Multi-segment with same hltv_ts** (HLTV rotation collision) — second file gets `_part2`. Vanishingly rare since HLTV's auto-suffix has minute resolution.
