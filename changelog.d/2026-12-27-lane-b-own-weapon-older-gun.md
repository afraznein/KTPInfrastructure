### Lane B: the own-weapon scenario plants an older gun on purpose (2026-12-27)

- `own_weapon_kill_scenario` failed the 12-25 nightly on a real `stats_logging` defect. The ledger
  gave a picked-up gun to whoever had dropped that type nearest to the spot in the last five minutes.
  Another player with the same gun had died 63 s earlier, 68 units from the pickup against 81 for the
  right one, so the kill logged nothing. Bots die at the same few places, so this came and went.
- KTPAMXX `stats_logging` 1.41.0 follows the gun entity instead. The scenario now stages that case
  every run rather than avoiding it: a third player with A's kind of gun dies on the spot where B will
  take A's, A dies at least 160 units away, and A's gun is moved to the spot. A ledger that goes by
  position fails every run. **Merge after the KTPAMXX change**, or the nightly goes red.
- The verdict names the cause when the line is missing and the older gun was nearer, and an `ok` says
  whether the older gun was tested. If no third player holds that gun the rest of the scenario still
  runs and the verdict says the case was skipped.
- Only `own_weapon_kill` lines logged by B are counted, so another bot's real own-weapon kill in the
  same window no longer reads as "saw 2".
- A pickup that never happened is `not_exercised` even when no line was logged: B holds no gun for the
  ledger to follow. It still fails the nightly, as before.
- A no longer runs while it dies, so its gun lands at its feet instead of off a ledge.
