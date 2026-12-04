### `ktp-stats-export.py`: post an idle heartbeat (2026-12-04)

- A timer run with nothing new to send (no matches in the window, or all of them
  already sent unchanged) now POSTs an empty `matches` list to the same ingest
  endpoint with the same secret. The site's stats-ingest health alert ages from
  the last clean run, so an exporter that stayed silent on a quiet league read as
  a dead one and would have paged staff every idle hour.
- A failed heartbeat fails the unit exactly as a failed match post does.
- No heartbeat on `--dry-run` or `--match-id` (rederive implies the latter).
- **Order:** install this only after the site accepts an empty `matches` list
  (keep-the-prac, deployed). Before that, every heartbeat is a 400 and the
  export unit fails every ten minutes.
