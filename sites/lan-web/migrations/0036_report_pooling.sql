-- What the player leaderboard needs beside each stored report.
--
-- official: 1 for an official match, 0 for one built only because staff named
-- it with --include. The leaderboard pools official reports only. Reports built
-- before this column existed were all official, hence the default.
--
-- player_ids: {"<name as the report shows it>": lan_players.id}, written by the
-- batch. Reports carry names only, so this is what lets a player who changes
-- alias between two nights stay one row. Never sent to a page.
ALTER TABLE lan_match_reports
  ADD COLUMN official   TINYINT(1) NOT NULL DEFAULT 1,
  ADD COLUMN player_ids JSON       NULL;
