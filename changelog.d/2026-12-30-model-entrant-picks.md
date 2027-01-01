### mmr: model entrant pick producer, dry run (2026-12-30)

- New `scripts/mmr/model_entrant.py`. For each playoff series that takes predictions on the website it prints
  the entry the weekly job's prediction model would make: its favourite on every map, so a sweep of exactly
  the maps that take the series, with no scores. The rule is an operator ruling after a Season 10 backtest
  showed no per-map edge.
- It writes nothing and calls no write endpoint. The website table cannot hold a row without an account yet;
  the writer is a later change.
- `--replay` prints the entry for every completed playoff series, each forecast before its own result is
  applied. On Season 10: series winner called in 13 of 19; the pick was the home side in 18 of 19, and the
  home side won 14 of 19.
- An unplayed series is forecast from the registered rosters. An exact 50% goes to the home side.
- `run_weekly.build_league_matches` also returns the registered rosters by season-team id, so the producer
  reads the rosters the ladder rated on and needs no second loader.
