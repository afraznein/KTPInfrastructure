### mmr: the challenger table runs the split production runs (2026-12-28)

- `challengers()` in `scripts/mmr/run_weekly.py` updated every arm without the match's
  performance shares, so with `--use-performance` on, its "champion" row was the even-split
  ladder and not the one that publishes ratings. Every arm now takes the shares.
- `ladder.Elo.update` accepts `shares` and applies them the way `OpenSkill.update` does (a side's
  movement redistributed between team-mates, total unchanged), so the elo arms are compared on
  the same footing.
- With no shares on a match nothing changes: both models read a missing share as 1.
