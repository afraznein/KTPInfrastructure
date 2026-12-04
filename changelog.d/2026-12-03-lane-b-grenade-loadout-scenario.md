### Lane B: KTPGrenadeLoadout spawn-window scenario with real bot grenades (2026-12-03)
- New opt-in scenario `grenade_loadout_spawn_window` (`--grenade-scenario`; workflow inputs
  `grenade_scenario`, default `false`, and `grenades_ref`, default `main`). It runs after the
  matches and before the door scenario. Lane B builds `KTPGrenadeLoadout.sma` from
  `grenades_ref` with `KTP_TEST_MODE=1`, overlays it on the image's production build, and
  writes a `grenade_loadout.ini` that gives every class 2 grenades (the local profile's ini is
  empty, which leaves Loadout inert).
- New diagnostic `KTPGrenadeDrive` (`ktp_gd_run <a|b> <configured>`). Every grenade is a real
  one: the bot draws it, the attack button is pressed and released, the DLL throws it, and the
  game's own Detonate path explodes it. The drive only decides when, by pushing the grenade's
  `nextthink` forward while it is held and setting `dmgtime`/`nextthink` to now to release it.
  - Leg `a`: throw, kill the thrower, hold the grenade until he respawns, detonate it while
    Loadout still has him queued. His count must equal the configured count. Loadout 1.0.13
    counted that detonation as a throw and fails here.
  - Leg `b`: needs a test-mode Loadout (`ktp_grenade_loadout_test_delay`, set to 4 s for the
    leg). Throw inside the window, hold the grenade until the task has run. The count must be
    configured minus the throws. 1.0.12 refunds the throw, and 1.0.13 has no test cvar, so the
    leg reports `not_exercised` on it.
- Judged on the `[GD]` lines plus Loadout's own debug line, by log order: a detonation or a
  throw that lands after Loadout processed the player is `not_exercised`, never a pass.
  `regression` (wrong count) and `pipeline` (the drive broke) fail the run; `not_exercised`
  is printed only, like the door scenario. Post-match log counters in a run that asks for it
  are not comparable with a normal run (the scenario kills two bots).
- Why Lane B and not Tier 2: the Tier 2 server has no connected client, so nothing there can
  throw a grenade (`test_practice_mode_grenade_refill.py` says the same about the natural
  detonation chain). Lane B is the only lane with players.
