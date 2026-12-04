### `lan-web`: staff can record a forfeit or a no-show (2026-12-03)

A result was two typed scores, so a forfeit had to be given an invented score, and the tiebreak
ladder uses score differential. Staff can now record a group match or a bracket series as a
**forfeit** or a **no-show**, naming the winner, from a small form on `/schedule` and `/bracket`.

- It is stored as a final result with a winner and no score. In the standings it is a win and a
  loss for the record, head-to-head and Buchholz, and adds nothing to either side's differential.
- In the bracket the winner advances as after any series.
- Staff only, allowed after results lock like any staff correction. One transaction writes the
  result, the result log (action `forfeit` or `noshow`) and the staff log (`result_forfeit`).
- The schedule and bracket show FORFEIT or NO-SHOW in place of a score, and a team's own match
  list shows "forfeit". Reporting a score over one makes it an ordinary result again.

No migration: which of the two it was is read from the result log.
