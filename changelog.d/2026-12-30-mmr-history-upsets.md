### mmr: the confident calls are published beside the upsets (2026-12-30)

- An upset is a match the prediction model called at more than 70% and got wrong. The count was published
  with no denominator, so a 0 did not say whether every confident call was right or none was made.
- `weekly_summary.json` gains `confident_calls`, and the digest states "N of M confident calls".
- A `version_history` row in `rating_methodology` carries `confident_calls` when the run counted it. Rows
  already published stay as they are.
- `upsets` and `upsets_pct` keep their meaning.
