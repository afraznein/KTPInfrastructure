-- Steam sign-in on registration. Requires 0027 (steam_key) first.
--
-- steam_verified_at is set when the row's SteamID came from a verified Steam
-- OpenID sign-in. NULL means a person typed it: a staff-added player, a staff
-- re-bind, or any row from before this migration. A free-agent listing carries
-- the same mark, and placement copies it onto the roster row.
--
-- lan_steam_openid_nonces makes an OpenID assertion single-use: the primary key
-- refuses a second presentation of one response_nonce. ascii_bin because a
-- nonce is case-sensitive and the default collation is not. Rows are removed
-- by the app once forget_after has passed.

ALTER TABLE lan_players
  ADD COLUMN steam_verified_at TIMESTAMP NULL AFTER steam_id;

ALTER TABLE lan_free_agents
  ADD COLUMN steam_verified_at TIMESTAMP NULL AFTER steam_id;

CREATE TABLE IF NOT EXISTS lan_steam_openid_nonces (
  nonce      VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  forget_after DATETIME NOT NULL,
  PRIMARY KEY (nonce),
  KEY idx_steam_nonce_forget (forget_after)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
