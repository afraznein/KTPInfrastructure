### Cron inventory: data server re-checked against the box; last `checkout@v3` example (2026-12-07)

- `ops/cron-inventory/data/cron.d/`: adds `check-hltv-api-drift`, `ktp-corpus-integrity-guard`,
  `ktp-credential-carrier-purge` and `ktp-hud-archive-retention`, refreshes `ktp-tier2-heartbeat`, and drops
  `ktp-fleet-audit` and a dated `.bak` that are no longer on the box. `ktp-backup-watchdog` differs from the box
  and is listed as a known disagreement.
- `docs/BUILDING.md`: the example workflow uses `actions/checkout@v6` and `actions/upload-artifact@v4`.
