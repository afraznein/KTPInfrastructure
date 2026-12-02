### `lan-web`: a bracket series result locks once a series it feeds has a result (2026-12-02)

A captain can no longer report or change a bracket series once any series fed by its winner or
loser is live or final. Staff still can, and such a staff change also writes a
`bracket_result_after_downstream` staff-action row in the same transaction. The captain's write
carries the lock in its SQL, so a report racing the later series' result does not land, and the
result-log row shares the guard. The bracket page hides the captain's form on a locked series.
Staff no longer need a roster row to report a series. No migration.
