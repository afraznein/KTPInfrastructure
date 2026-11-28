-- Scope team names and player Discord links per edition.
--
-- 0001 made lan_teams.name and lan_players.discord_id unique across every
-- edition, and rosters are kept between events (they feed roster history), so a
-- team or player returning from philly-2026 could not register for the next
-- one. Both keys now include the edition.
--
-- Existing rows backfill as philly-2026 through the column default, which is
-- then dropped: a writer that forgets the edition must fail, not land in 2026.
--
-- lan_players carries its own edition so its unique key can include it; the
-- composite foreign key holds it equal to its team's, so a player cannot sit on
-- a team from another edition. ON UPDATE CASCADE carries the roster along if a
-- team's edition is ever corrected.
--
-- DDL autocommits per statement. If one fails part-way, migrate.py does not
-- record the file and a re-run trips on the column that already exists: check
-- SHOW CREATE TABLE and finish by hand rather than re-running.

ALTER TABLE lan_teams
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  DROP INDEX uq_lan_teams_name,
  ADD UNIQUE KEY uq_lan_teams_edition_name (edition, name),
  ADD UNIQUE KEY uq_lan_teams_id_edition (id, edition);

ALTER TABLE lan_teams ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_players
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  DROP INDEX uq_lan_players_discord,
  ADD UNIQUE KEY uq_lan_players_edition_discord (edition, discord_id);

ALTER TABLE lan_players ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_players
  ADD KEY idx_lan_players_team_edition (team_id, edition),
  ADD CONSTRAINT fk_lan_players_team_edition FOREIGN KEY (team_id, edition)
    REFERENCES lan_teams (id, edition) ON DELETE CASCADE ON UPDATE CASCADE;
