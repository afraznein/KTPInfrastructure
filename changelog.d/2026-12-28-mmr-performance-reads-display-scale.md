### mmr: performance weighting reads the published component scale (2026-12-28)

- `scripts/mmr/performance.py` read `ratings.ktpr_v2.players[].components` as z-scores. The
  published report carries them on the display index (100 + 15 z) and says so in `display_scale`.
  Read as z-scores every player landed past `MAX_SHARE`, and a side where everyone has the same
  raw share normalises to 1.0 each: with `--use-performance` on, all 1,033 roster slots across 87
  S10 matches had a share of exactly 1.0. The reader now converts with the payload's own scale; a
  payload without one (the engine-side report) is read as z-scores, as before. The upset dossiers
  read the same scores and are corrected with it.
- `apply_performance` counts a match as split only when its shares differ, so an even split under
  the flag reads "0 of N matches split" in the log instead of "87 of 106".
- `rating_methodology` publishes `performance_weighting.enabled` from what the run did. It was
  hardcoded `false`.
- Effect on the 106 completed S10 matches at strength 0.35 and damping 6: shares run 0.29 to 1.82,
  202 of 218 players hold a distinct rating against 143 with even splits, log-loss 0.6761 against
  0.6765 (paired gap under one standard error), and the lean picks the winner in 68 of 106
  matches against 66. Player ratings move on the next weekly run.
