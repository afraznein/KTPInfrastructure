-- A channel post that did not arrive, kept so the staff page can list it the
-- way 0037 keeps a refused DM: a KTP Discord Relay post (staff alerts, photo
-- removal requests, feedback) or the announcement webhook.
--
-- excerpt is the start of the message, so staff can tell which alert was lost
-- and repost it by hand. Staff see it; it is never sent to a public page.
CREATE TABLE IF NOT EXISTS lan_post_failures (
  id          INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  route       VARCHAR(16)     NOT NULL,     -- 'relay' or 'webhook'
  channel_id  BIGINT UNSIGNED NULL,         -- the relay's target; NULL for the webhook
  code        INT             NULL,         -- Discord's error code, where it gave one
  detail      VARCHAR(160)    NULL,
  excerpt     VARCHAR(120)    NULL,
  failed_at   TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_lan_post_failures_at (failed_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
