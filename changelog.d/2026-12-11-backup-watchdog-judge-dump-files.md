### backup watchdog: judge the storage-box copies by presence, size and mtime (2026-12-11)

- `scripts/ktp-backup-watchdog.sh`: the storage-box leg compared with `rsync -ani` and counted any
  itemized file line as a missing dump. Itemize lines also report attribute-only differences, and the
  box holds the dumps at 644 against 600 here, so its first scheduled run (12-11 08:30) reported all
  three newest dumps missing while they sat on the box at the same size and mtime. It now lists the
  remote directory with `rsync --list-only` and judges each newest dump itself: absent, a different
  size, or an mtime more than a second away is a finding; permissions are not.
- `KTP_BACKUP_MAX_AGE_HOURS` overrides the 192 h age limit (tests use it; the default is unchanged).
- `tests/unit/test_backup_watchdog.py`: missing, short, other-mtime and one-second-skew cases, plus a
  regression test on the storage-box listing and itemize lines captured on 2026-12-11
  (`tests/fixtures/backup_watchdog/`, account id removed). The old comparison fails that test.
