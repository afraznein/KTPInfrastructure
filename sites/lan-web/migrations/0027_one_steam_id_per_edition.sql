-- One SteamID, one roster per edition. Requires 0020 (edition scope) first.
--
-- steam_key is the account in one spelling, 'Y:Z', computed from steam_id the
-- way app/registration.steam_key does: STEAM_0 and STEAM_1 are one account, and
-- a 17-digit SteamID64 is converted. Anything else (NULL, a typo) is NULL, and
-- NULLs never collide, so unparseable rows are left for staff rather than
-- blocking the migration.
--
-- RUN tools/check_duplicate_steam_ids.sql FIRST. The unique key fails to build if
-- two rows in one edition already share an account; resolve those on the
-- identity page, then apply this.
--
-- Two statements: if the second fails, migrate.py does not record the file.
-- Check SHOW CREATE TABLE lan_players and finish by hand rather than re-running.

ALTER TABLE lan_players
  ADD COLUMN steam_key VARCHAR(24) AS (
    CASE
      WHEN steam_id REGEXP '^STEAM_[0-9]:[01]:[0-9]{1,10}$'
        THEN SUBSTRING(steam_id, 9)
      WHEN steam_id REGEXP '^[0-9]{17}$'
           AND CAST(steam_id AS UNSIGNED) BETWEEN 76561197960265728 AND 76561202255233023
        THEN CONCAT((CAST(steam_id AS UNSIGNED) - 76561197960265728) MOD 2, ':',
                    (CAST(steam_id AS UNSIGNED) - 76561197960265728) DIV 2)
      ELSE NULL
    END) STORED;

ALTER TABLE lan_players
  ADD UNIQUE KEY uq_lan_players_edition_steam (edition, steam_key);
