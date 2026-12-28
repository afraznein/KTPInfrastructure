### mmr: the performance split uses the KTPR blend's own weights (2026-12-28)

- `run_weekly.performance_scores` blended the four published KTPR components equally. It now
  passes `performance.ktpr_blend()`, which reads the weights from `KtprV2Config` (swing 0.55,
  output 0.45, kast_f and multikill 0), so the split and the rating cannot drift apart
  (operator ruling 2026-12-28). The upset dossiers read the same scores and follow.
- Measured on 106 completed season matches, 87 with a usable report, walk-forward after a
  10-match burn-in (96 scored), paired against the equal blend: OpenSkill log-loss 0.6738
  against 0.6744 (gain 0.0005, standard error 0.0002), the Elo 0.6285 against 0.6292 (0.0007,
  0.0003). Shares built from kast_f and multikill alone score no better than an even split
  (0.6749 and 0.6300). Winners picked do not change.
- Player ratings move a little on the next weekly run: Spearman 0.996 against the equal blend's
  final mu, mean absolute change 0.226.
- Has an effect only once the split itself works, which is the display-scale fix to
  `performance.components_by_alias`. Before that fix every share is 1 under either blend.
