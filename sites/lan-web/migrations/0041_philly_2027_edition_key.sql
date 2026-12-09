-- Rename the 2027 edition's key from denver-2027 to philly-2027.
--
-- The event moved to Philadelphia and its name already says so, but the key
-- still showed in URLs and page source. Every table with an edition column moves
-- its rows, the lan_editions record moves, and the lan_settings keys that carry
-- the edition (terms:<edition>:<name>, stats_published:<edition>,
-- awards_published:<edition>) are renamed. Nothing is deleted except a row whose
-- exact twin already sits on the new key.
--
-- Run with lan-web STOPPED: a running process still on the old key would write
-- a registration under it after this commits.
--
-- DML only, in one transaction: a failure anywhere rolls the whole rename back
-- and migrate.py does not record the file, so it can be fixed and re-run. Every
-- statement matches only rows still on the old key, so a re-run is a no-op.
--
-- Refuses (a duplicate-entry error on mig0041_refused, naming the reason) when
-- the new key already holds a lan_editions row or a lan_settings value that
-- differs from the old one. Rows on the new key in any other table make the
-- update fail on that table's unique key, which also rolls everything back.
--
-- lan_teams cascades the key to lan_players and lan_invites, and lan_players to
-- lan_player_aliases. lan_match_reports references lan_report_batches with no
-- ON UPDATE rule, so batches are copied to the new key, the reports moved, and
-- the old batches deleted.

CREATE TEMPORARY TABLE IF NOT EXISTS mig0041_refused (
  reason VARCHAR(191) NOT NULL PRIMARY KEY
) ENGINE=InnoDB;

START TRANSACTION;

INSERT INTO mig0041_refused (reason)
SELECT 'refused: lan_editions philly-2027 row differs' FROM (
  SELECT 1 AS n UNION ALL SELECT 2
) twice
JOIN lan_editions d ON d.edition = 'denver-2027'
JOIN lan_editions p ON p.edition = 'philly-2027'
WHERE NOT (d.name <=> p.name AND d.starts_on <=> p.starts_on AND d.ends_on <=> p.ends_on
           AND d.venue_name <=> p.venue_name AND d.venue_address <=> p.venue_address
           AND d.timezone <=> p.timezone AND d.map_pool <=> p.map_pool
           AND d.server_count <=> p.server_count AND d.rosters_lock_at <=> p.rosters_lock_at);

INSERT INTO mig0041_refused (reason)
SELECT 'refused: lan_settings philly-2027 value differs' FROM (
  SELECT 1 AS n UNION ALL SELECT 2
) twice
JOIN (
  SELECT 1 AS hit FROM lan_settings o
  JOIN lan_settings n ON n.k = REPLACE(o.k, ':denver-2027', ':philly-2027')
  WHERE (o.k LIKE '%:denver-2027' OR o.k LIKE '%:denver-2027:%') AND NOT (o.v <=> n.v)
  LIMIT 1
) clash;

DELETE d FROM lan_editions d
JOIN lan_editions p ON p.edition = 'philly-2027'
WHERE d.edition = 'denver-2027';

UPDATE lan_editions SET edition = 'philly-2027' WHERE edition = 'denver-2027';

DELETE o FROM lan_settings o
JOIN lan_settings n ON n.k = REPLACE(o.k, ':denver-2027', ':philly-2027')
WHERE o.k LIKE '%:denver-2027' OR o.k LIKE '%:denver-2027:%';

UPDATE lan_settings SET k = REPLACE(k, ':denver-2027', ':philly-2027')
WHERE k LIKE '%:denver-2027' OR k LIKE '%:denver-2027:%';

UPDATE lan_teams SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_players SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_invites SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_player_aliases SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_free_agents SET edition = 'philly-2027' WHERE edition = 'denver-2027';

INSERT INTO lan_report_batches (edition, day, matches, failed, built_at, released_at, released_by)
SELECT 'philly-2027', day, matches, failed, built_at, released_at, released_by
FROM lan_report_batches WHERE edition = 'denver-2027';
UPDATE lan_match_reports SET edition = 'philly-2027' WHERE edition = 'denver-2027';
DELETE FROM lan_report_batches WHERE edition = 'denver-2027';

UPDATE lan_announcements SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_award_candidates SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_award_selections SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_award_staff_votes SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_awards SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_bracket SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_demos SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_matches SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_photos SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_report_scope SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_result_audit SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_result_flags SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_schedule SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_stations SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_streams SET edition = 'philly-2027' WHERE edition = 'denver-2027';
UPDATE lan_veto SET edition = 'philly-2027' WHERE edition = 'denver-2027';

COMMIT;

DROP TEMPORARY TABLE IF EXISTS mig0041_refused;
