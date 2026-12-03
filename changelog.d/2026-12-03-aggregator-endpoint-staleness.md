### `ktp-data-server-health.sh`: per-endpoint aggregator staleness (2026-12-03)

- New health leg `ktp-profile-aggregator-endpoint=<ip:port>`: pages when one
  endpoint's base `ktp_telemetry_watermarks` row has not moved in
  `AGGREGATOR_ENDPOINT_STALE_SEC` (3600 s) while another endpoint is current.
  The fleet-wide leg reads the newest row only, so a single host refused by the
  pinned `known_hosts` after a rebuild stayed hidden behind the other servers.
  A whole-daemon stall stays one page (the fleet-wide leg). Retired endpoints
  go in `AGGREGATOR_EXCLUDED_ENDPOINTS` (default: the deleted Chicago 27019).
  The query is bounded by `max_execution_time`; a failed query reports
  `ktp-profile-aggregator-endpoint=query-failed`.
- `docs/SERVER_SETUP.md`: host-rebuild step to refresh every pinned host-key
  store (aggregator `known_hosts`, `ktp_hostkeys.py` `PINS`, the admin bot's
  `hostkeys.py`, the file distributor's `hostKeySha256`).
