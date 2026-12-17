### `ktp-ac-retention`: opt-in connection telemetry is deleted after 90 days (2026-12-14)

`scripts/ktp-ac-retention.sh` gains a seventh sweep that deletes `ktp_ac_conn_telemetry_samples`
and `ktp_ac_conn_telemetry_sessions` rows older than `CONN_TELEMETRY_RETENTION_DAYS` (default 90,
matching the server net rows' identity horizon; 0 keeps everything). Until now those tables were
kept until the player revoked. Age is `server_now_utc`, the API's UTC clock when the bundle
arrived (KTPAntiCheat migration 165), so a recompute's re-insert does not restart it; rows from
before 165 age by `ingested_at`. Samples are deleted before their sessions against cutoffs read
once, in `BATCH_SIZE` batches through `idx_ct_server_now`. Until migration 165 is applied the
sweep logs a skip and the run still completes. `DRY_RUN=1` reports both counts.
