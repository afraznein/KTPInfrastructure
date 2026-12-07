### Data-server health: the evidence-set tables are ungranted on purpose (2026-12-07)

- `scripts/ktp-data-server-health.sh`: the grants check no longer pages on `ktp_ac_session_evidence_sets` and
  `ktp_ac_standing_disposition_bindings` lacking a SELECT for the analytics login. They hold per-session file
  hashes, which link accounts, so they stay locked. Exact-name match; a neighbouring name still pages.
