### game-host scripts: provisioner preflight, bounded restart posts, quiet chrt, crash reports on a full /tmp (2026-12-04)

- `provision/provision-gameserver.sh` checks for the chrt template and the
  fleet-health alerter in pre-flight, before it changes anything, and stops with
  a message when run as a lone downloaded copy. `docs/DEPLOYING.md` now clones
  the repo instead of downloading the one script. The header and summary say
  "every 5 minutes", which is what the timer does.
- `ktp-scheduled-restart.sh.example`: both Discord calls carry
  `--max-time 15`, so a relay that accepts and never answers cannot hold the
  restart before the servers stop.
- `ktp-apply-chrt.sh.in` skips a governor path it cannot write, so a guest with
  no cpufreq no longer logs an error every five minutes.
- `deploy-chrt-service.sh --chicago` maps only the four instances Chicago runs.
- `report_core.py` posts before writing its sidecars and treats a failed
  sidecar write as non-fatal, keeping the delivery state in memory: a full /tmp
  no longer silences a crash, and a `.reported` that cannot be written no longer
  re-posts it every scan.
- Tests that only grepped source now run the code: both chrt generators'
  render lines, the provisioner's limits, rc.local, summary, oversubscription
  and pre-flight blocks, the clone script's live-host guard, and the manifest
  installer's SSH connect.
