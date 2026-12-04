-- A dated list of announcements, one row per post, kept per edition.
--
-- posted_at and edited_at are UTC, written by the app: the public page shows
-- them on the venue's clock, so they must not depend on the session time zone.
CREATE TABLE IF NOT EXISTS lan_announcements (
  id         INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  edition    VARCHAR(32)     NOT NULL,
  title      VARCHAR(120)    NOT NULL,
  body       TEXT            NOT NULL,
  posted_at  DATETIME        NOT NULL,
  edited_at  DATETIME        NULL,
  posted_by  BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (id),
  KEY idx_lan_announcements_edition_posted (edition, posted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
