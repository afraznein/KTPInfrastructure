-- Event identity fixes: an alternate SteamID a registered player may use for one
-- edition. Requires 0020 (edition scope) first: the key below pairs a player with
-- its edition the way 0020 pairs a team with its edition. Independent of 0022,
-- 0023 and 0024.
--
-- Re-binding a player's own Discord account or SteamID needs no schema: it
-- rewrites lan_players in place, and the old value, new value and reason go to
-- lan_admin_audit in the same transaction.
--
-- An alternate is scoped to one edition and never replaces the primary
-- steam_id, which stays the player's identity. Revoking keeps the row, because
-- whoever reviews the event's anticheat evidence needs every SteamID that was in
-- force during the weekend, not only the ones still active. active_steam_id is
-- NULL once revoked, so a revoked alternate does not block the SteamID being
-- given to someone else, while two live alternates for one SteamID in one
-- edition are refused by the key.
--
-- DDL autocommits per statement. If one fails part-way, migrate.py does not
-- record the file: check SHOW CREATE TABLE and finish by hand rather than re-running.

ALTER TABLE lan_players
  ADD UNIQUE KEY uq_lan_players_id_edition (id, edition);

CREATE TABLE IF NOT EXISTS lan_player_aliases (
  id               INT UNSIGNED NOT NULL AUTO_INCREMENT,
  edition          VARCHAR(32) NOT NULL,
  player_id        INT UNSIGNED NOT NULL,
  steam_id         VARCHAR(32) NOT NULL,
  reason           VARCHAR(255) NOT NULL,
  created_by       BIGINT UNSIGNED NOT NULL,
  created_by_name  VARCHAR(96) NULL,
  created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  revoked_at       TIMESTAMP NULL,
  revoked_by       BIGINT UNSIGNED NULL,
  revoke_reason    VARCHAR(255) NULL,
  active_steam_id  VARCHAR(32) AS (IF(revoked_at IS NULL, steam_id, NULL)) STORED,
  PRIMARY KEY (id),
  UNIQUE KEY uq_lan_player_aliases_active (edition, active_steam_id),
  KEY idx_lan_player_aliases_player (player_id, edition),
  CONSTRAINT fk_lan_player_aliases_player FOREIGN KEY (player_id, edition)
    REFERENCES lan_players (id, edition) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
