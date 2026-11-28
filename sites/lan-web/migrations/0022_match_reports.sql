-- Generated match reports (box score, weapons, duels), one nightly batch per day.
--
-- Written by tools/build_lan_reports.py, read by app/match_reports.py. These live
-- in ktp_lan and not under the site folder because a file there is served
-- whatever stats_published says; here the route checks the flag before reading.
--
-- A day's reports are visible to staff as soon as the batch writes them and to
-- the public only once stats_published is on AND staff have released that
-- day's batch, so each night's batch gets a staff look before it goes out.

CREATE TABLE IF NOT EXISTS lan_report_batches (
  edition       VARCHAR(32)  NOT NULL,
  day           DATE         NOT NULL,
  matches       INT UNSIGNED NOT NULL DEFAULT 0,
  failed        JSON         NULL,          -- match keys the batch could not build
  built_at      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  released_at   TIMESTAMP    NULL,          -- NULL = staff preview only
  released_by   VARCHAR(64)  NULL,
  PRIMARY KEY (edition, day)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Rewritten wholesale for a day by each run of that day's batch.
-- payload is the generator's public-report-v1 document, display names only.
CREATE TABLE IF NOT EXISTS lan_match_reports (
  match_key         VARCHAR(64)  NOT NULL,
  edition           VARCHAR(32)  NOT NULL,
  day               DATE         NOT NULL,
  map_name          VARCHAR(64)  NOT NULL,
  team_a            VARCHAR(96)  NOT NULL,
  team_b            VARCHAR(96)  NOT NULL,
  contract_version  VARCHAR(16)  NOT NULL,
  payload           JSON         NOT NULL,
  payload_sha256    CHAR(64)     NOT NULL,
  built_at          TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (match_key),
  KEY idx_lan_match_reports_day (edition, day),
  CONSTRAINT fk_lan_match_reports_batch FOREIGN KEY (edition, day)
    REFERENCES lan_report_batches (edition, day) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
