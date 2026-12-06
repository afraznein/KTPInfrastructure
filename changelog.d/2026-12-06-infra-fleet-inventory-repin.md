### docs: inventory re-pinned from a 2026-12-06 host read, and the health cron re-captured (2026-12-06)

- `docs/LIVE_SCRIPT_INVENTORY.md`: every path was hashed on its host on 2026-12-06. 45 rows whose live
  md5 equals the blob at `main` now pin the last commit to touch the path and drop `SUPERSEDED`
  (34 on the data server including `ktp-install-freshness.sh` and `ktp-render-banlist.sh`, the filled
  `hltv-api.py`, and `ktp-report-core` and `ktp-scheduled-restart.sh` on all five game hosts). The
  `hlstats.pl` and `ktp-apply-chrt.sh` rows carry their new md5s. Three rows stay `SUPERSEDED` and the
  new section says why: `ktp-stats-export.py`, `ktp-tier2-stack-drift.py`, and
  `ktp-credential-carrier-purge.sh` (install held; the box holds a third version).
- `ops/cron-inventory/data/cron.d/ktp-data-server-health`: re-captured from the box. It is now the
  minute-17 job with the lock and timeout, byte-identical to `scripts/ktp-data-server-health.cron`, so
  the README's known disagreement for it is gone.
