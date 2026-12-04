-- A captain DM that Discord refused, kept so the staff page can list it.
--
-- Discord does not say in advance whether a member accepts DMs from server
-- members; the refusal (code 50007) arrives only when a send is tried.
CREATE TABLE IF NOT EXISTS lan_dm_failures (
  id          INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  discord_id  BIGINT UNSIGNED NOT NULL,
  code        INT             NULL,
  detail      VARCHAR(160)    NULL,
  failed_at   TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_lan_dm_failures_at (failed_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
