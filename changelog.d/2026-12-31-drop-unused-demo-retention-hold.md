### CI Install: spent hold on `ktp-demo-retention.sh` removed (2026-12-31)

- `config/ci-install-held.tsv` no longer carries the `/usr/local/bin/ktp-demo-retention.sh` row. The hold ran out on
  2026-11-30 and the file is not stale, so the `outside-list` job printed `NOTE held-file UNUSED-HOLD` for it on every
  run. The file now holds no rows; nothing about what gets installed changes.
