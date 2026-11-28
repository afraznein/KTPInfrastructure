-- Free agents: a signed-in player without a team lists themselves so captains
-- can find them and staff can place them. Requires 0021 (team registration)
-- first: placement writes lan_players.is_sub, which 0021 adds.
--
-- The list is public. steam_id is stored for staff and shown publicly only
-- when show_steam is set; the app's public read never selects it otherwise.
--
-- One listing per player per edition. Placing a free agent deletes the row and
-- writes a confirmed lan_players row in the same transaction; withdrawing deletes it.
--
-- Single statement, so it cannot half-apply.

CREATE TABLE IF NOT EXISTS lan_free_agents (
  id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  edition       VARCHAR(32) NOT NULL,
  discord_id    BIGINT UNSIGNED NOT NULL,
  discord_name  VARCHAR(64) NULL,
  display_name  VARCHAR(64) NOT NULL,
  steam_id      VARCHAR(32) NOT NULL,
  show_steam    TINYINT(1) NOT NULL DEFAULT 0,
  role          VARCHAR(64) NOT NULL,
  experience    VARCHAR(200) NULL,
  availability  VARCHAR(200) NULL,
  notes         VARCHAR(1000) NULL,
  created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    TIMESTAMP NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_lan_free_agents_edition_discord (edition, discord_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
