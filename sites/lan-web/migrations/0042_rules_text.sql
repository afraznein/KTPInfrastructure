-- The tournament rules and code of conduct, editable by master staff.
--
-- One row per edition. doc is the rules as JSON (parts, sections with a fixed
-- anchor each, rules with a number and a body); NULL until the first save, and
-- until then the page shows the text shipped in app/rules_default.json.
-- version goes up by one on every save, so a form opened before someone else's
-- save is refused rather than overwriting it.
--
-- The change log is lan_admin_audit (actions rules_edit, rules_add,
-- rules_remove, rules_retitle), written in the same transaction as the text.
CREATE TABLE IF NOT EXISTS lan_rules (
  edition     VARCHAR(32)     NOT NULL,
  doc         MEDIUMTEXT      NULL,
  version     INT UNSIGNED    NOT NULL DEFAULT 0,
  updated_by  BIGINT UNSIGNED NULL,
  updated_at  TIMESTAMP       NULL,
  PRIMARY KEY (edition)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
