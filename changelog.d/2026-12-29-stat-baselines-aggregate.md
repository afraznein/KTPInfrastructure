### season aggregates: stat baselines per map, class and division (2026-12-29)

- `report_service aggregate` builds a new kind, `stat_baselines`: the distribution of nine per-player stats
  overall, per map and per main class, from the reports it already pools. Distributions only, no names or ids.
- The weekly MMR job builds `stat_baselines_division`: the same distributions per division and per class within
  a division, for the current season. It is the job that can read a fixture's division from the website. The
  file is published on `mmr-ratings` and imported by `mmr_import_published`, like the ratings.
- Each stat carries the share of its variance that map, class and division account for, so a consumer can tell
  which comparison means something. Cells under 60 player-maps are marked `low_sample`.
- `report_sync` publishes both kinds. Nothing on the website reads them yet.
- Takes effect once the report host pulls this change: `stat_baselines` on its next aggregate run,
  `stat_baselines_division` after the next weekly run publishes it.
