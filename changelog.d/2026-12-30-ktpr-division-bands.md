### season aggregates: KTPR placement inside each division (2026-12-30)

- The weekly MMR job builds a new kind, `ktpr_division_bands`: each player's season KTPR placed among the players
  of their division, with a rank and a percentile. A player needs five maps in a division to be placed there.
- Only the top groups are named: `top_10` from the 90th percentile and `top_25` from the 75th. No lower group
  has a name.
- The season value is the leaderboard's method run over the per-map ratings in the published reports, so it is
  the leaderboard rating and not a second one. Rows carry the published name, never an id.
- The file is published on `mmr-ratings`, imported by `mmr_import_published` through the same guarded
  `import-mmr` command, and published to the website by `report_sync`. Nothing on the website reads it yet.
- The weekly job now reads the season's reports once for both division documents.
- Takes effect once the report host pulls this change, after the next weekly run publishes the file.
