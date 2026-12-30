### season aggregate: stat baselines per map and per class (2026-12-29)

- `report_service aggregate` builds a new kind, `stat_baselines`: the distribution of nine per-player stats
  overall, per map and per main class, from the reports it already pools. Distributions only, no names or ids.
- Each stat carries the share of its variance that map and class account for, so a consumer can tell which
  comparison means something. Cells under 60 player-maps are marked `low_sample`.
- `report_sync` publishes the kind. Nothing on the website reads it yet.
- Takes effect on the report host's next aggregate run after it pulls this change.
