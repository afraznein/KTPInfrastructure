### mmr: evidence constant 6 -> 2 at the S10/S11 boundary (2026-12-14)

- `EVIDENCE_K` in `scripts/mmr/ladder.py` drops from 6 to 2. It only damps match predictions toward
  50%; player ratings are not touched, and the favoured side never changes. The published
  methodology picks up the new `k` on the next weekly run.
- 6 was fitted on the first nine S10 matches. Over the full season, `k=2` was first on log-loss on
  the weekly 10-match holdout (0.5878, same 70% accuracy) and better walk-forward over 64 matches
  (0.6604 -> 0.6513). Damping off was worse (0.6818), so this is a re-tune, not a removal.
- The weekly challenger table swaps its `k=2` arm for `k=6`, so the digest keeps reporting the
  gap to the value it replaced.
