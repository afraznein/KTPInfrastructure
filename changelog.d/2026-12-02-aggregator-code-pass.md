### `ktp-data-server-health.sh` and `spike_signatures.py`: aggregator code-pass fixes (2026-12-02)

- New health leg `ktp-profile-aggregator=stale`: pages when no
  `ktp_telemetry_watermarks` row has moved in `AGGREGATOR_STALE_SEC` (900 s,
  about three cycles). `is-active` alone passes a daemon hung on a MySQL lock
  or crash-looping under `Restart=`. Gated on the unit file; a failed query
  reports `ktp-profile-aggregator=query-failed`.
- The `[KTP_SPIKE]` umbrella regex now requires the tag directly after the log
  timestamp, so a chat line quoting the format no longer parses as a spike.
  The vendored copy in KTPProfileAggregator gets the same regex.
