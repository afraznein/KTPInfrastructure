### mmr: a momentum curve that cannot be fitted uses the pooled one, not zero (2026-12-30)

- A map's lift curve is fitted over the lag bins where the objective rate is above the team's baseline, and the
  fit needs two such bins. A map whose lift sat in the first bin alone got `A 0 / lam 0`, so the ledger paid
  no momentum on it at all.
- `curves_by_map` now gives that kind the pooled curve and marks it: the tuple gains a fourth element
  `"pooled"`, and `momentum_params.json` writes `"uses": "pooled"` beside the values.
- A kind with no lift in the first bin keeps its zero curve.
- `momentum_params.json` is refit on the corpus it was last fitted on. Two cap curves change, `dod_armory_b7`
  and `dod_saints2_b5e`; every other value is identical.
- Momentum credit is still research and in no rating.
