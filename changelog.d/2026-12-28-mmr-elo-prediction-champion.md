### mmr: an Elo makes the predictions, OpenSkill keeps the ratings (2026-12-28)

- Operator ruling 2026-12-28. `ladder.prediction_model()` (Elo, K 30, K 50 for a player's first
  15 matches, unseeded) now produces everything the weekly job says about predictions: the
  digest's calls, accuracy, log-loss, Brier, calibration error, the upsets and the accuracy
  history. `ratings_current.json`, the `mmr_openskill` payload and `division_offsets.json` still
  come from OpenSkill and do not change.
- Evidence, 106 completed season matches with production's performance split: walk-forward
  after a 10-match burn-in (96 scored), Elo 0.6292 log-loss against OpenSkill's 0.6743, a paired
  gap of 0.0451 with standard error 0.0168 (2.7). Second half of the season alone: 0.6062
  against 0.6752. Over all 106 the published figures go from 60.4% accuracy and 0.6761 log-loss
  to 66.0% and 0.6354. Calls at 60% or more: Elo 27 right of 32, OpenSkill 25 right of 39.
  Neither model has a miss at 70% or more this season.
- The challenger table's champion row is the Elo. OpenSkill stays in it as
  `openskill default (rating model)`, so each digest reports the gap between the two.
- `weekly_summary.json` gains `prediction_model`, `rating_model_accuracy` and
  `rating_model_log_loss`. Each new accuracy-history row carries `prediction_model`; rows
  published before this have no such key and were scored by OpenSkill.
- The methodology document's `mmr.prediction` now describes the Elo. The damped OpenSkill
  prediction it used to describe moves to `mmr.prediction.rating_model`.
- The accuracy history changes model in the week this merges. The step in that series is the
  model, not the league.
