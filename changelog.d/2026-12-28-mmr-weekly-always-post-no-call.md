### mmr: the weekly issue always posts, and an exact 50% is no call (2026-12-28)

- `mmr-weekly.yml` posted only when a call at 70% or more was wrong or a challenger beat the
  champion. The 2026-12-14 run, at `k=6`, met neither and posted nothing, and #1288 reports no
  wrong 70% call from either model. The digest is now posted every week, and a quiet week says
  that nothing stood out. A run with no completed matches writes `weekly_issue.md` too.
- A forecast of exactly 50% was scored as a call for the away team, so it counted as right
  whenever the away side won. `ladder.metrics` now leaves it out of accuracy and reports how many
  calls were made; the digest shows both and marks such a match "no call". Log-loss, Brier and
  calibration still cover every match. Accuracy is empty, not 0%, when no call was made.
- The recent-results table read the favoured side off a probability rounded to three places, so a
  50.04% home lean showed as an away lean. It now reads the unrounded value.
