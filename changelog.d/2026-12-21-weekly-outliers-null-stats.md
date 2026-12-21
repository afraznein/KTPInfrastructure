### weekly outliers: a NULL stats row no longer kills the run, and a crash no longer dates last week's report (2026-12-21)

- `scripts/weekly_outliers.py`: the 12-21 Monday run died after 28 s on `int('NULL')` in `load()`.
  One 12-man half had every player's kills, deaths, headshots and damage NULL in `ktp_match_stats`,
  and `mysql --batch` prints SQL NULL as the string `NULL`. A count read as `NULL` (or empty) is now
  zero-filled for display and marks the row `stats_missing`, which sends the half down the existing
  no-data path: not scored, out of every baseline, listed on the report's no-data line. One NULL count
  is enough, because zero-filling a single column would score it as a real zero.
- The script now exits 3 when the run itself fails (an uncaught exception, or a MySQL error that used
  to surface as `SystemExit` with exit 1). Exit 1 stays "the report was written and a half reached
  `--alert-z`"; 0 and 2 are unchanged.
- `scripts/systemd/ktp-weekly-outliers.service`: the wrapper copies `latest.md` to `week-<date>.md`
  only on exit 0 or 1 AND only if `latest.md` was written during this run. On 12-21 the traceback's
  exit 1 copied the previous week's `latest.md` to `week-2026-12-21.md`. The mtime check also covers a
  traceback the script never reaches its handler for (an import or syntax error after an install).
- Every non-zero exit still fails the unit, so `OnFailure` still posts a crash. The health sweep ignores
  only exit 1 for this unit, so an exit 3 is also reported there.
