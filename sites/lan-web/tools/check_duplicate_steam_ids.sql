-- READ-ONLY. Run before migrations/0027: lists every edition where two roster rows
-- name one Steam account, spelled any way. Zero rows means 0027 will apply.
-- The positive-control row counts the rows examined, so an empty answer is
-- distinguishable from a query that read nothing.

SELECT 'rows examined' AS what, NULL AS edition, NULL AS steam_key, COUNT(*) AS n,
       NULL AS player_ids
FROM lan_players
UNION ALL
SELECT 'duplicate', edition, k, COUNT(*), GROUP_CONCAT(id ORDER BY id)
FROM (
  SELECT id, edition,
    CASE
      WHEN steam_id REGEXP '^STEAM_[0-9]:[01]:[0-9]{1,10}$'
        THEN SUBSTRING(steam_id, 9)
      WHEN steam_id REGEXP '^[0-9]{17}$'
           AND CAST(steam_id AS UNSIGNED) BETWEEN 76561197960265728 AND 76561202255233023
        THEN CONCAT((CAST(steam_id AS UNSIGNED) - 76561197960265728) MOD 2, ':',
                    (CAST(steam_id AS UNSIGNED) - 76561197960265728) DIV 2)
    END AS k
  FROM lan_players
) keyed
WHERE k IS NOT NULL
GROUP BY edition, k
HAVING COUNT(*) > 1;
