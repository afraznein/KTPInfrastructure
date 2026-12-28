### ktpr: blend weights fitted to map results, definition 3 (2026-12-28)

- `KtprV2Config` in `scripts/ktpr_v2.py` goes from the hand-set weights (swing 0.40, kast_f 0.25,
  output 0.25, multikill 0.10) to the fit: **swing 0.55, output 0.45, kast_f 0, multikill 0**
  (operator ruling 2026-12-28). `definition_version` 2 -> 3, `calibration`
  `uncalibrated_baseline` -> `fitted_to_map_result`, `SCHEMA_VERSION` 45 -> 46.
- Every stored `ktpr_v2` rating moves. Components do not: all four are still measured and
  published, and a component at weight 0 is not in the rating. No key is added or removed, so
  the DTO contract version is unchanged.
- Evidence, on 132 published official map reports of the season: walk-forward by match night,
  91 maps scored, each map predicted from team mean rating with its own map left out. Hand-set
  log-loss 0.6110 and 64.8% of winners picked; the fixed 0.55 / 0 / 0.45 / 0 weights 0.5844
  (paired gain 0.0265, standard error 0.0120). Night-block bootstrap: swing 0.55 [0.18, 0.80],
  output 0.43 [0.16, 0.78]; kast_f above 0.05 in 5% of resamples and multikill in 6%.
- A match where only zero-weight components had a source is now `unavailable`, where it would
  have divided by zero.
- The fit is in-season. The same test on the next season alone is the out-of-sample check, and
  the ratings stay provisional until it runs. `PROVISIONAL_NOTICE` and the methodology text say
  "fitted on one season" instead of "uncalibrated".
- Not changed: `config/class_swing_offsets.json`, the season aggregate's `BETA` and
  `SHRINKAGE_K`, and the MMR performance split, which blends the four published components
  equally and does not read these weights.

**Operator step:** stored reports keep definition 2 until they are regenerated at schema 46 and
re-synced. Until then the site shows the old ratings and the season aggregate mixes both
definitions.
