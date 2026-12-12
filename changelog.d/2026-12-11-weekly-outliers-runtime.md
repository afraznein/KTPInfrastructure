### weekly outliers: linear z-scores, batched and cached match detail (2026-12-11)

- `scripts/weekly_outliers.py`: the 11-30 and 12-07 runs hit the unit's 30-minute limit after
  13-15 CPU-minutes. Run records show the runtime climbing every week (about 6 min on 10-19, 26 min
  on 11-23). Two causes, both growing with the season:
  - `zscores` rebuilt the "others" list for every member of every map and player group, which is
    quadratic in the group. With 21,314 player-halves, several maps above 3,000, and 16 metrics,
    that was most of the CPU time. It now works from each group's sums: 1.3 s on 21k synthetic rows,
    with results equal to the old version (a test compares them).
  - The halves query read every season match's AC fires (5.3 M rows), ran a dependent hit lookup per
    traced fire, and joined the MyISAM `hlstats_Events_Latency` table with a full scan, every week.
    That detail now comes from its own query (`detail_sql`), run 100 matches at a time. The
    latency read is one hash join per batch (EXPLAIN). With `--cache`, matches that ended more than
    3 days ago are kept in a TSV and never read again. The halves query itself now reads only InnoDB
    tables.
  - Each query logs its row count and duration to the journal.
- `scripts/systemd/ktp-weekly-outliers.service`: passes `--cache /var/lib/ktp-weekly-outliers/detail-cache.tsv`.
  The first run reads the whole season in batches and saves each batch, so a killed first run still
  makes progress.
- No schema change and no new index.
