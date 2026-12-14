### scripts: `tick-ab-arm.py` ignores open match rows older than 8 h (2026-12-14)

- `scripts/tick-ab-arm.py`: the open-match gate now refuses only on an `ended_at IS NULL` row that
  started less than 8 h ago, the same bound KTPAntiCheat's `/api/match/current` and its orphan sweep
  use. The 43 never-closed orphans from May to July sat on DEN 27015 and every A/B instance, so the
  tool could not arm them. Older rows are counted as `stale_open_matches` in the ledger line. An
  unparseable `started_at` still refuses.
- `tests/unit/test_tick_ab_arm.py`: a May orphan passes, a row from an hour ago still refuses, and the
  cutoff is exclusive at exactly 8 h.
