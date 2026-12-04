-- A captain's "this reported score is wrong" flag to staff. The result itself
-- stays as reported; staff correct it the usual way and mark the flag resolved.
--
-- score_a and score_b are the result as it stood when it was flagged.
CREATE TABLE IF NOT EXISTS lan_result_flags (
  id           INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  edition      VARCHAR(32)     NOT NULL,
  scope        VARCHAR(8)      NOT NULL,
  ref          VARCHAR(16)     NOT NULL,
  team_id      INT UNSIGNED    NOT NULL,
  flagged_by   BIGINT UNSIGNED NOT NULL,
  flagged_name VARCHAR(96)     NULL,
  score_a      INT             NULL,
  score_b      INT             NULL,
  note         VARCHAR(240)    NULL,
  created_at   TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  resolved_at  TIMESTAMP       NULL,
  resolved_by  BIGINT UNSIGNED NULL,
  PRIMARY KEY (id),
  KEY idx_lan_result_flags_open (edition, resolved_at),
  KEY idx_lan_result_flags_ref (scope, ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
