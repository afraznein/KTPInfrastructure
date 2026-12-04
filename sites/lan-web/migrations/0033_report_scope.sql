-- Which matches the nightly report batch leaves out, and why.
--
-- by_staff=1 is a decision someone made with --exclude or --include; it holds
-- until the opposite flag reverses it. by_staff=0 is what the last build of
-- that day held on its own (a match type that is not official, or a half with
-- no end time) and is rewritten by each build of the day.
CREATE TABLE IF NOT EXISTS lan_report_scope (
  edition    VARCHAR(32)  NOT NULL,
  match_key  VARCHAR(64)  NOT NULL,
  by_staff   TINYINT(1)   NOT NULL,
  day        DATE         NOT NULL,
  decision   VARCHAR(8)   NOT NULL,
  reason     VARCHAR(16)  NOT NULL,
  detail     VARCHAR(200) NULL,
  noted_at   TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (edition, match_key, by_staff),
  KEY idx_lan_report_scope_day (edition, day)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
