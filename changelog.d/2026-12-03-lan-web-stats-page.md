### `lan-web`: a public player leaderboard pooled from released match reports (2026-12-03)

`/stats` adds up each player's numbers across the released reports of an edition: matches, kills,
deaths, plus-minus, K/D, headshots and headshot rate, damage and damage per match, accuracy (all
hits over all shots), captures, team kills, and a weapons board. It reads the same rows as
`/reports/` under the same rule, so it is public once `stats_published` is on and updates when
staff release a night; staff see unreleased nights as a preview. No rating is computed or shown:
KTPR stays a post-event build.

- Official matches only. The batch now stores `official` on each report; a match built with
  `--include` has a report and is left off the board.
- The batch also stores, privately, which roster row each report name is (`player_ids`), so a
  player who changes alias between nights stays one row. Reports without it pool by name.
- A column is shown only where the reports carry it. Assists and cap breaks come from the HUD
  event tables, which nothing fills during an event; while no report of the edition carries
  either, the board has no column for it and says so under the table. A metric a report marks
  unavailable adds nothing and is named as missing or incomplete.

Migration `0036_report_pooling.sql` adds `official` and `player_ids` to `lan_match_reports`;
apply it before the next batch run. Without it the page says stats are not available.
