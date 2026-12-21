### Lane B: the own-weapon scenario stops tripping over its own fixture (2026-12-21)

- `own_weapon_kill_scenario` failed nightly runs in three ways that were all the fixture, not the
  pipeline. Read from the `[OW]` trace in the run artifacts since 11-21:
  - **No line after a real pickup** (6 of the 44 runs with a trace). In 4, A had been alive
    through a round restart. The branch's own runs measured why: after a restart every player's
    primary reaches DODX's weapon poll as a pickup exactly 4 s after `dod_client_spawn`, at round-live
    (57 of 59 and 46 of 47 primary pickups in the two runs). `WeaponsCheck` fires on any
    nonzero-to-nonzero change of `pev->weapons`, so stats_logging claims that gun off the ground,
    finds nothing and records its first owner as unknown. A's gun was then nobody's, and B killing A
    with it could not log a line. Runs where A really died and respawned after the restart passed.
    The other 2 (12-03, 12-07) had no restart and the old trace does not explain them; the new
    `[OW] PICK` line will.
  - **No gun in 8 s** (synthetic pickup). Either an enemy killed B during the window, or B's drop
    put it on another gun that it took at once, so it could not take A's.
  - **One gun out of reach**: in 12-19 (also a class-change restart) A's gun fell off a ledge, and
    B took it about 263 units from A's body, past the ledger's 256-unit claim radius.
- `KTPAssistDrive` now mirrors the ledger's pickup record from the same two DODX forwards and only
  picks an A whose gun did not arrive as a pickup this life, puts B in god mode for the window, and drops a
  second gun if B grabs one. It logs every primary pickup with the time since that player's spawn
  (`[OW] PICK`) and each of B's pickups with its distance from where A died, and the verdict names
  that distance when it is past the claim radius. Statuses are unchanged: a synthetic pickup is
  still `not_exercised` and still fails the nightly.
- The round-restart pickup is a real stats_logging gap as well: after every round win each player's
  gun is held as nobody's, or takes the stamp of a gun lying near them, so own-weapon kills are
  undercounted and can be misattributed. This change only stops the scenario from picking such an
  A; the fix belongs in KTPAMXX.
