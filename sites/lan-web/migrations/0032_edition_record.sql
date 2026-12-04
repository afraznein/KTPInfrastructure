-- One row per edition: when and where the event is. Every column is optional;
-- a missing row or a NULL column means "not set yet", and the name and time
-- zone then fall back to LAN_EDITION_NAME and LAN_TIMEZONE.
--
-- rosters_lock_at is UTC, written by the app. map_pool is a comma-separated
-- list of map names in pool order.
CREATE TABLE IF NOT EXISTS lan_editions (
  edition         VARCHAR(32)       NOT NULL,
  name            VARCHAR(64)       NULL,
  starts_on       DATE              NULL,
  ends_on         DATE              NULL,
  venue_name      VARCHAR(120)      NULL,
  venue_address   VARCHAR(255)      NULL,
  timezone        VARCHAR(64)       NULL,
  map_pool        TEXT              NULL,
  server_count    SMALLINT UNSIGNED NULL,
  rosters_lock_at DATETIME          NULL,
  updated_at      TIMESTAMP         NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (edition)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
