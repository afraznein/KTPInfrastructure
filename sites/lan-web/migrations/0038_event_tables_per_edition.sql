-- Give the event tables an edition, so the next event can be seeded, drawn and
-- bracketed while the last one's archive keeps its rows.
--
-- lan_schedule, lan_bracket, lan_stations, lan_streams, lan_awards, lan_photos
-- and lan_demos had no edition, so the only way to start a new event was
-- tools/reset_for_event.py, which deleted every one of them, the 2026 archive's
-- demos, photos and award ballots included. lan_veto and lan_result_audit are
-- keyed by a bracket key ('QF1') that every edition reuses, so they get one too.
--
-- Every existing row backfills as philly-2026 through the column default, which
-- is then dropped, the same way 0020 scoped teams and players: a writer that
-- forgets the edition must fail, not land in 2026. Nothing is deleted or
-- rewritten apart from the new column.
--
-- Three unique keys every edition reuses now include it: a bracket key, an
-- award slug, a veto step. The old keys held across the whole table, so the
-- backfilled rows cannot collide under the new ones.
--
-- DDL autocommits per statement. If one fails part-way, migrate.py does not
-- record the file and a re-run trips on the column that already exists: check
-- SHOW CREATE TABLE for each table below and finish by hand rather than
-- re-running.

ALTER TABLE lan_schedule
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  ADD KEY idx_sched_edition_round (edition, round);
ALTER TABLE lan_schedule ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_bracket
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  DROP INDEX uq_bracket_mkey,
  ADD UNIQUE KEY uq_bracket_edition_mkey (edition, mkey);
ALTER TABLE lan_bracket ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_veto
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  DROP INDEX uq_mkey_step,
  ADD UNIQUE KEY uq_veto_edition_mkey_step (edition, mkey, step_no);
ALTER TABLE lan_veto ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_result_audit
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  ADD KEY idx_audit_edition_scope_ref (edition, scope, ref);
ALTER TABLE lan_result_audit ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_stations
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  ADD KEY idx_stations_edition (edition, sort_order);
ALTER TABLE lan_stations ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_streams
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  ADD KEY idx_streams_edition (edition, sort_order);
ALTER TABLE lan_streams ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_awards
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  DROP INDEX uq_award_slug,
  ADD UNIQUE KEY uq_awards_edition_slug (edition, slug);
ALTER TABLE lan_awards ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_photos
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  ADD KEY idx_photos_edition (edition, uploaded_at);
ALTER TABLE lan_photos ALTER COLUMN edition DROP DEFAULT;

ALTER TABLE lan_demos
  ADD COLUMN edition VARCHAR(32) NOT NULL DEFAULT 'philly-2026' AFTER id,
  ADD KEY idx_demos_edition (edition, uploaded_at);
ALTER TABLE lan_demos ALTER COLUMN edition DROP DEFAULT;

-- The event-state settings become one row per edition, k = '<name>:<edition>',
-- as stats_published (0029) and awards_published (0035) already are: the four
-- publish switches, both polls, the map skipped, the draw, the frozen playoff
-- seeding and the final placements. Each current value is copied onto
-- philly-2026, the edition they describe, so the archive reads what it read
-- before; every other edition starts unset (closed, unpublished, not drawn).
-- An existing per-edition row is left alone. The old bare rows are kept: the
-- previous release still reads them if the app is rolled back, and nothing new
-- reads or writes them. Single statement, so it cannot half-apply.

INSERT IGNORE INTO lan_settings (k, v)
SELECT CONCAT(s.k, ':philly-2026'), s.v
FROM lan_settings s
WHERE s.k IN ('seeding_results_published', 'map_skip_results_published',
              'schedule_sat_published', 'schedule_sun_published',
              'poll_open', 'map_skip_poll_open', 'skip_map', 'active_draw',
              'playoff_seeds', 'playoff_team_count', 'final_placements');
