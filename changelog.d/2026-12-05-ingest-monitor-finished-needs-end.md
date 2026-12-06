### scripts: the ingest monitor counts a match as finished only once its end arrived (2026-12-05)

- `scripts/hlstatsx-ingest-monitor.py`: `FINISHED` now also requires an `end_status` on the match and no
  row at `expired`. An end_time alone is not an end: a half closed by `KTP_HALF_END` with the match end lost,
  or by the stats daemon expiring an idle match (`end_status = 'expired'`, afraznein/KTPHLStatsX#209), has
  one too, and the summary-vs-events and missing-half checks then reported a "summary is SHORT" or a missing
  half whose real cause is a lost end. The daemon's own `KTP_MATCH_UNAGGREGATED` alarm reports that case.
- The comment above `SETTLE_MINUTES` no longer says `ktp_match_stats` is written once at match end: mid-match
  score writes fill per-half rows too (afraznein/KTPHLStatsX#205), but kills still arrive only at the end.
- `scripts/ktp-stats-export.py`: the `statsComplete` comment states the property it rests on, that only the
  match-end aggregation writes the `half = 0` total, instead of naming `KTP_MATCH_END` as the only writer of
  the table. No behaviour change.
- `tests/unit/test_ingest_monitor_finished_needs_end.py` evaluates the script's own `FINISHED` text in SQLite
  against completed, expired, lost-end, mixed and revived matches.
