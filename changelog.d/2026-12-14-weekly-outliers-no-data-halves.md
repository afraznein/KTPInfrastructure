### weekly outliers: halves with no activity are listed, not scored (2026-12-14)

- `scripts/weekly_outliers.py`: `ktp_match_stats` has a row per half for every player on a match's
  roster, including a substitute in the half he did not play: 0 kills, 0 deaths, 0 damage and no AC
  fires. The 12-14 report ranked two of them from official `1797213436-CHI1` second and fourth, on
  `deaths z=-5.1` and `z=-4.5`. One player joined at the start of half 2, the other played half 1
  only. A half with no kills, deaths, damage or fired shot is now excluded from scoring, from every
  player and map baseline, and from the chronic, movers and servers sections. The report lists such
  halves on their own line. A half with shots but no kills or deaths is still scored.
- Effect on the 12-14 data (recomputed from the run's TSV): the two CHI1 halves leave the top 15 and
  the alert list (33 halves at z >= 3 become 31). Nothing new crosses the alert line. The worst score
  is unchanged at 6.6, so the run still exits 1. The season holds 162 such stub halves out of 26,019.
- The exit-code contract is unchanged: exit 1 when a scored half reaches `--alert-z`. A no-data half
  has no score and cannot trigger it.
