### analytics: shot placement finds its shots by match, not by player (2026-12-13)

- `sql/analytics/shot_placement_fact.sql` reads the match's shots through `idx_match` and then
  looks each shooter up in the roster. Before, MySQL led with the roster and fetched shots through
  `idx_join(player_id)`, so it read every shot the twelve players had ever fired (336 k to 640 k
  rows on the matches measured) to keep one match's ~5 k. It was the slowest statement in the
  report run: 3 to 38 s per new match in the slow log, about 0.5 to 0.7 s now.
- `FORCE INDEX (idx_match)` and `STRAIGHT_JOIN` fix the order inside the shots CTE, and
  `NO_MERGE(sh)` keeps that CTE a block of its own; merged, the optimizer reorders it and the
  roster leads again. Output is unchanged: the old and new statements returned byte-identical
  rows on three finished production matches.
- `tests/e2e_stats/test_shot_placement_plan.py` also runs the pre-change form, asserts identical
  rows, that the shots block starts from `s` on `idx_match` with an `eq_ref` roster lookup, and
  (control) that without the hints the CTE is merged.
