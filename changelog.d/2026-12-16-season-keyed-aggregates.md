### season aggregates name their season; methodology weeks count from the season row (2026-12-16)

- `scripts/report_sync.py`: every `ktp.season_aggregate` row it posts now carries `season_id`, the
  one `ktp.season` whose `starts_on..ended_on` holds the run's `--since` floor. The aggregates are built
  from the same floor, so the floor names their season. No match, or more than one, refuses the
  aggregate step before any POST; a run with nothing to post never asks. The already-synced set is still
  read across every season by `(kind, revision)`, because the MySQL source numbers revisions per kind
  with no season and a revision published under S10 must not be re-posted under S11 at rollover.
  Needs keep-the-prac migration `20261216140000_season_aggregate_season_key` applied first (until both
  are in, the aggregate step fails loudly and retries; it writes no wrong row).
- `scripts/mmr/methodology.py`: the hard-coded S10 start is gone. `resolve_season()` picks the season
  from `ktp.season` (the live or playoffs season, otherwise the newest season that has started, or
  `run_weekly.py --season N`) and raises on a live season without `starts_on`, two live seasons, or no
  started season. The payload gains `season: {number, starts_on}`. A prior payload from another season
  contributes no history rows, and the publish guard lets a new season start its own history while
  still refusing to drop a week of the season being published.
