### Tier 2: drop the 12-man, draft and ktp_ot routing xfails (2026-12-11)

- `test_12man_routes_to_12man_channel`, `test_draft_routes_to_draft_channel` and
  `test_ktp_ot_routes_to_competitive_channel` lose their non-strict xfails. They XPASSed
  on all 17 full Tier 2 runs on `main` and its PRs since the test_10 unpause fix merged
  (2026-12-11 00:15Z through 17:35Z), with no reruns. The 12-man test failed into its
  xfail on every main run before that fix, which was the leaked pause, not a routing race.
- A routing regression in these three now fails the run instead of reading as an XFAIL.
