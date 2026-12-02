### `scripts`: the health check pages a renamer region that never stamps, and reads the AC retention success stamp (2026-12-02)

- `ktp-data-server-health.sh`: the renamer read leg compares against the
  expected region set (`RENAMER_EXPECTED_REGIONS`, default `ATL CHI DAL DEN NY`,
  plus the renamer's own `expected_regions` in `state.json`) and reports
  `hltv-demo-renamer-read=<REGION>` for a region with no `last_read_ok` stamp as
  well as a stale one. It looped only over the stamps present, so a region that
  never stamped never paged. A `state.json` that cannot be parsed now reports
  `hltv-demo-renamer-state=unreadable` instead of nothing.
- `ktp-data-server-health.sh`: the AC retention leg keys on
  `/var/lib/ktp-ac-retention/last-success`, which the sweep touches only after
  every pass finished, instead of the log's mtime, which an aborted run also
  moves. The absent token is now `ktp-ac-retention-stamp=absent`.
