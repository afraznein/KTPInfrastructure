### lan-web: the 2026 scoreboard loader refuses later editions (2026-12-10)

- `tools/load_match_scoreboard.py` now refuses an edition that has a match-report batch, and an
  edition with no scoreboard yet, before it writes anything (and on `--dry-run`). Reloading the
  2026 record still works. Later editions get per-match stats from `/reports/` only, so one match
  cannot carry two assist totals.
- Plan and the production read it rests on: `docs/runbooks/LAN_MATCH_STAT_STORES.md`.
