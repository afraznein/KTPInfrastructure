### Lane B: the door drive pins its bot's facing (2026-12-21)
- `KTPAssistDrive`'s door drive now holds the bot's yaw from inside each of the bot's own moves
  (ReAPI `RH_SV_AllowPhysent`, enabled only while a drive runs). new_bot turns its bot toward
  the next waypoint before every move, so the yaw the drive wrote once was gone a frame later
  and each leg's facing was a coin flip: release passed in 1 of 5 runs. The bot now faces
  south while it walks into the leaf, then the leg's yaw while it stands in the arc.
- The walk ends, and the bot is frozen, the moment the leaf starts to move. A bot left walking
  blocked the opening swing itself and the drive aborted with the door near closed (the
  release abort at door yaw -10.1 in run 50158290012). A `[DD] TOUCHED` line records where
  the door was when the walk stopped.
- The facing check stays: a sample on the wrong side is still `not_exercised` and retried,
  and would now mean the pin did not hold.
