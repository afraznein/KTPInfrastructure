### ktpr: season leaderboard shrinkage refit, method v2.3 (2026-12-28)

- `SHRINKAGE_K` in `scripts/ktpr_season.py` goes from 1.3 to **4.0** and `METHOD_VERSION` from
  `ktpr_v2.2` to `ktpr_v2.3` (operator ruling 2026-12-28). `BETA` is unchanged. The aggregate key
  stays `leaderboard_ktpr_v22`.
- 1.3 was the ratio of within-player to between-player variance on a 71-match corpus, with the
  sampling noise of each player's mean left inside the between figure. On the season's 132
  published official map reports, for the 166 players with 3 or more maps: within 0.455,
  observed between 0.184, of which 0.059 is noise, so 0.125 is real and the ratio is 3.64 (3.43
  with the definition 2 weights). A held-out fit agrees: predicting a player's mean on one random
  half of the maps from the shrunk mean on the other, 40 splits, error is lowest at k = 5 (k = 4
  with the definition 2 weights) and within 0.0011 of that from 3.5 to 6. At 1.3 it is 0.1883
  against 0.1687 at 4.
- What a reader sees: every season rating moves toward the league average, thin records most. A
  3-map player keeps 43% of their strength-of-schedule rating where they kept 70%; a 13-map
  player keeps 76% where they kept 91%.
- The website computes its own copy of this leaderboard (`keep-the-prac`
  `src/features/stats/ktpr-season.ts`) and pins the same constants. It needs the same change in
  the same step, or the two leaderboards disagree.

**Operator step:** the data server's aggregate job uses the new constant once the report host
runs this version of `scripts/ktpr_season.py`.
