-- awards_published becomes one row per edition: lan_settings k = 'awards_published:<edition>'.
--
-- The awards board of an edition now reads that edition's own row, so resetting
-- the site for the next event no longer unpublishes the last one's board.
--
-- This copies the single flag's current value onto philly-2026, the only
-- edition with an awards board, so the archive stays exactly as public as it
-- is now. Every other edition starts unpublished. An existing per-edition row
-- is left alone. The old 'awards_published' row is kept: the previous release
-- still reads it if the app is rolled back, and nothing new reads or writes it.
--
-- Single statement, so it cannot half-apply. A database with no
-- 'awards_published' row (built from empty) inserts nothing.

INSERT IGNORE INTO lan_settings (k, v)
SELECT 'awards_published:philly-2026', s.v
FROM lan_settings s
WHERE s.k = 'awards_published';
