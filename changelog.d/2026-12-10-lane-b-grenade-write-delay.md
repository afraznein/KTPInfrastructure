### Lane B: measure how soon a grenade count sticks after spawn (2026-12-10)

- The grenade-loadout scenario gains leg c. With Loadout off, KTPGrenadeDrive (0.3)
  kills one bot per offset (the spawn frame, the next frame, 0.1 s and 0.5 s), writes
  a count different from the class default with `dodx_set_grenade_ammo`, and reads it
  back a second later. The report names the shortest offset that sticks, which is
  what Loadout's 0.5 s delay could shrink to. A 0.5 s write that does not stick fails
  the run; a short or refused sample is `not_exercised`. Opt-in with the other legs
  (`grenade_scenario: true`).
