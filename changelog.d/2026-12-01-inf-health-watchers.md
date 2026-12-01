### `scripts`, `monitoring`, `ops`: watchers that cannot hang, confirm delivery, and survive a bad core (2026-12-01)

The hourly data-server health check had no lock, no overall timeout and unbounded
MySQL and curl calls, with its one Discord post as the last statement; several
watchers recorded an alert as sent without checking it landed; one bad core could
put the crash reporter into systemd's start limit for good.

- `scripts/ktp-data-server-health.cron`: `flock -n` and `timeout 600` on the cron
  line, and one log line when a run is skipped or killed.
- `scripts/ktp-data-server-health.sh`: every `mysql` call is bounded
  (`HEALTH_MYSQL_TIMEOUT`, default 60 s); the relay post has `--max-time`; the embed
  is capped at 3,900 characters with a "+N more" tail; service, timer and HLTV keys
  are constant (state in the detail), so `activating` to `failed` is one fault, not
  a recovery plus a new one. Hit-registration scoring moved out (below);
  `ktp-hitreg-score.timer` joins `CRITICAL_TIMERS`.
- `scripts/ktp-hitreg-score.sh`, `scripts/systemd/ktp-hitreg-score.{service,timer}`,
  `scripts/systemd/dropins/ktp-hitreg-score.service.d/` (new): the
  `ktp_hitreg_quality` INSERT as its own hourly unit at `:07`, with `OnFailure=`.
- `scripts/ktp-backup-watchdog.sh`: the offsite leg now asks the rsync-only storage
  box whether the newest dump of each database arrived (an `rsync -ani` dry run,
  bounded); the alert post has `--fail` and `--max-time` and says when it did not land.
- `monitoring/fleet-health/ktp-fleet-health.sh`, `scripts/hltv-restart-all.sh`,
  `scripts/ktp-hltv-api-drift-guard.sh`: `--fail`/`--max-time` on the post, and dedupe
  state is committed only when the post was accepted.
- `monitoring/crashreporter/report_core.py`: each core is processed in its own
  `try`; gdb output decodes with replacement and a gdb that cannot run is a result;
  sidecars are written atomically; inotify fires on `close_write` only.
- `scripts/ktp-systemd-alert.py`: a last-post stamp from the future is clamped to now.
- `ops/data-server/needrestart/conf.d/50-ktp-no-auto-restart.conf`: adds `mysql`,
  `hltv-api`, `ktp-file-distributor` and `hltv-demo-renamer`.
- Not applied by this change; install steps are in the PR.
