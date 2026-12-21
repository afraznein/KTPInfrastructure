### Lane B: the own-weapon scenario stops tripping over its own fixture (2026-12-21)

- `own_weapon_kill_scenario` failed nightly runs in three ways that were all the fixture, not the
  pipeline. Read from the `[OW]` trace in the run artifacts since 11-21:
  - **No line after a real pickup** (6 of the 44 runs with a trace). In 4, A was alive at a round restart and came
    back as a different class. DODX's weapon poll fires on any nonzero-to-nonzero change of
    `pev->weapons`, so the new loadout arrived as a pickup right after `dod_client_spawn`, and
    stats_logging recorded that gun's first owner as unknown. A's gun was then nobody's, and B
    killing A with it could not log a line. A same-class restart, or a real death in between,
    passed. The other 2 (12-03, 12-07) had no restart and the trace does not explain them; the new
    `[OW] PICK` line is there to.
  - **No gun in 8 s** (synthetic pickup). Either an enemy killed B during the window, or B's drop
    put it on another gun that it took at once, so it could not take A's.
  - **One gun out of reach**: in 12-19 (also a class-change restart) A's gun fell off a ledge, and
    B took it about 263 units from A's body, past the ledger's 256-unit claim radius.
- `KTPAssistDrive` now mirrors the ledger's pickup record from the same two DODX forwards and only
  picks an A that still holds its spawn loadout, puts B in god mode for the window, and drops a
  second gun if B grabs one. It logs every primary pickup with the time since that player's spawn
  (`[OW] PICK`) and each of B's pickups with its distance from where A died, and the verdict names
  that distance when it is past the claim radius. Statuses are unchanged: a synthetic pickup is
  still `not_exercised` and still fails the nightly.
- The class-change case is a real stats_logging gap as well (it can undercount own-weapon kills
  after a round win); this change only stops the scenario from picking such an A.
