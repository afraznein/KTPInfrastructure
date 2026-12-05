### Data-server scripts: four checks that could not fail now can (2026-12-04)

- Hit-registration "stale" leg (`ktp-data-server-health.sh`): counts finished
  halves of every match type in `HITREG_SHOT_DETAIL_TYPES` (default 23, the
  fleet's `ktp_shot_detail_types`), not 12-man halves only. A week of league
  matches and scrims with a dead emitter now pages.
- Carrier purge (`ktp-credential-carrier-purge.sh`): `find`'s status decides
  `SWEEP_COMPLETE`; a killed sweep prints `SWEEP_INCOMPLETE`, a failed delete is
  logged and counted as failed, and either ends in `PURGE_INCOMPLETE`, exit 1.
  A complete real run touches `/var/lib/ktp-credential-carrier-purge/last-complete`,
  and the health check pages when that stamp is over 8 days old (with one window
  of grace after the cron job is enabled).
- Backup example: `umask 077`; a failed config `tar` fails the run (exit 2, no
  prune, no heartbeat) instead of being hidden. The config sources are
  `KTP_BACKUP_CONFIG_SOURCES`, defaulting to the old list.
- Backup watchdog: requires a recent, non-trivial `configs_*.tar.gz`, and an
  offsite config that names no targets is a problem rather than an OK.
