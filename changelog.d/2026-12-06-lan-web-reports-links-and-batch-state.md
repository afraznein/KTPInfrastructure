### lan-web: each match report is tied to its schedule or bracket row, and staff see each night's batch (2026-12-06)

- `migrations/0039_report_links.sql`: `lan_match_reports` gains `schedule_id` and `bracket_id` (nullable,
  cleared if the row is deleted) and `fallback_names`.
- `tools/build_lan_reports.py`: the batch matches each report's two rostered teams to the edition's
  `lan_schedule` or `lan_bracket` row. A pair that met twice is narrowed to a playoff series that has
  started or a group game reported that day; if it still cannot tell, it links neither. A side that fell
  back to a generic name links nothing. The dry run prints the match it chose.
- `lan_report_batches.failed` now stores each failed match with its reason; `status` lists them, and
  older batches' bare keys still read.
- `/reports/` (staff only): a Batches panel with each day's count, release state and failed matches,
  and a tag on any report with fallback names or no schedule or bracket row. The public neither sees nor
  reads any of it.
