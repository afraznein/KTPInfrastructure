### mmr: evidence constant back to 6 (2026-12-28)

- `EVIDENCE_K` in `scripts/mmr/ladder.py` returns from 2 to 6 (operator ruling 2026-12-28). It only
  damps match predictions toward 50%; player ratings are not touched, and the favoured side never
  changes. The published methodology picks up the new `k` on the next weekly run.
- Measured on the 106 completed S10 matches with production's division seeding: `k=6` scores
  better than `k=2` on all three cuts. All matches 0.6765 against 0.6863, walk-forward after a
  10-match burn-in 0.6748 against 0.6856 (n=96), last-10 holdout 0.6854 against 0.7371. Accuracy is
  the same in each. The paired gap is about 0.7 standard errors every time, so this is not a
  resolved difference; the ruling prefers the less confident of two constants the data cannot
  separate. The published log-loss moved 0.6765 -> 0.6863 on the same 106 matches when `k=2`
  shipped.
- The weekly challenger table swaps its `k=6` arm back for `k=2`, so the digest keeps reporting
  the gap.
