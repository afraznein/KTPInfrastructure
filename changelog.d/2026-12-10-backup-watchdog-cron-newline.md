### cron: track the backup watchdog's cron.d file; the box copy is being ignored (2026-12-10)

- `scripts/cron.d/ktp-backup-watchdog`: new tracked source for `/etc/cron.d/ktp-backup-watchdog`.
  The data server's copy lacks its final newline, so cron logs "Missing newline before EOF, this
  crontab file will be ignored" and has not run the backup watchdog in the current journal. Installing
  this file fixes it; that install is a host write and is not part of this change.
- `tests/unit/test_cron_d_final_newline.py`: every `scripts/cron.d` source must end in a newline.
- `ops/cron-inventory/README.md`: the watchdog disagreement now names its cause, and the missing
  `ktp-fleet-audit` entry is recorded as the deliberate 2026-10-05 retirement in favour of
  `.github/workflows/fleet-audit.yml`.
