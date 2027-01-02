### Match reports and the stats export: a replayed half no longer counts the attempt it replaced (2027-01-02)

When a half is reset and played again on another map, the stats daemon now moves
`ktp_matches.start_time` to the replay and keeps the first attempt's rows under
the same match id and half (`KTPHLStatsX`#225). The report and the export read
rows by match id and half only, so they would have added both attempts together.

- `scripts/abandoned_attempt.py` finds such a half by its `created_at`, which
  still holds the first start, and every event table the report and the
  accumulation scorer read is then read without the abandoned time. A player who
  appears only in the abandoned attempt leaves the roster.
- `scripts/ktp-stats-export.py` does the same for the box score it sends to the site.
- The rule drops no real row: on recent production halves no row of any stream
  was dated before its half's `start_time`.
- `ktp_match_stats` has no clock, so it can still hold both attempts. For a
  replayed match the two reconciliation checks against it warn instead of
  withholding the report.
- A match without a replayed half runs the same queries as before, and no stored
  report is of a match with one. Stored values do not change, so
  `SCHEMA_VERSION` stays as it is.
