-- Self-service team registration: a captain registers a team, then invites
-- each player by a single-use link. Requires 0020 (edition scope) first: the
-- invite table's foreign key is the (id, edition) key 0020 adds.
--
-- A team with registered_by set came through the sign-up form and stays off
-- the public pages until approved_at is set. Teams staff add by hand leave
-- registered_by NULL and are public as before.
--
-- Only the token's sha256 is stored. A link cannot be shown again, so re-sending
-- one mints a new token and the old link stops working.
--
-- lan_players.invite_id is unique, so one invite can seat one player even if two
-- accepts race. ON DELETE SET NULL keeps the player if an invite row is ever
-- deleted; the app revokes invites rather than deleting them.
--
-- DDL autocommits per statement. If one fails part-way, migrate.py does not
-- record the file: check SHOW CREATE TABLE and finish by hand rather than re-running.

ALTER TABLE lan_teams
  ADD COLUMN registered_by BIGINT UNSIGNED NULL,
  ADD COLUMN registered_at TIMESTAMP NULL,
  ADD COLUMN approved_at TIMESTAMP NULL,
  ADD COLUMN approved_by BIGINT UNSIGNED NULL;

CREATE TABLE IF NOT EXISTS lan_invites (
  id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
  edition      VARCHAR(32) NOT NULL,
  team_id      INT UNSIGNED NOT NULL,
  token_hash   CHAR(64) NOT NULL,
  label        VARCHAR(64) NOT NULL,
  steam_hint   VARCHAR(32) NULL,
  is_sub       TINYINT(1) NOT NULL DEFAULT 0,
  created_by   BIGINT UNSIGNED NULL,
  created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  sent_at      TIMESTAMP NULL,
  send_count   INT NOT NULL DEFAULT 1,
  accepted_at  TIMESTAMP NULL,
  accepted_by  BIGINT UNSIGNED NULL,
  revoked_at   TIMESTAMP NULL,
  revoked_by   BIGINT UNSIGNED NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_lan_invites_token (token_hash),
  KEY idx_lan_invites_team_edition (team_id, edition),
  CONSTRAINT fk_lan_invites_team_edition FOREIGN KEY (team_id, edition)
    REFERENCES lan_teams (id, edition) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE lan_players
  ADD COLUMN is_sub TINYINT(1) NOT NULL DEFAULT 0,
  ADD COLUMN invite_id INT UNSIGNED NULL,
  ADD UNIQUE KEY uq_lan_players_invite (invite_id),
  ADD CONSTRAINT fk_lan_players_invite FOREIGN KEY (invite_id)
    REFERENCES lan_invites (id) ON DELETE SET NULL;
