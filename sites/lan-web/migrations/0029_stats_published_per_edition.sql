-- stats_published becomes one row per edition: lan_settings k = 'stats_published:<edition>'.
--
-- The app now reads only the running edition's row, and treats every other
-- edition's stats as its published record. Opening a new edition therefore
-- starts unpublished instead of inheriting the last event's switch.
--
-- This copies the single flag's current value to every edition the site knows
-- (the two the static build names, plus any edition with a team), so the
-- running edition reads exactly what it read before. An existing per-edition
-- row is left alone. The old 'stats_published' row is kept: the previous
-- release still reads it if the app is rolled back, and nothing new reads it.
--
-- Single statement, so it cannot half-apply. A database with no
-- 'stats_published' row (built from empty) inserts nothing.

INSERT IGNORE INTO lan_settings (k, v)
SELECT CONCAT('stats_published:', e.edition), s.v
FROM lan_settings s
CROSS JOIN (
  SELECT 'philly-2026' AS edition
  UNION SELECT 'denver-2027'
  UNION SELECT edition FROM lan_teams
) e
WHERE s.k = 'stats_published';
