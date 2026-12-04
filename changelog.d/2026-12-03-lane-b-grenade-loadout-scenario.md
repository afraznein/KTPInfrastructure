### Lane B: KTPGrenadeLoadout spawn-window scenario with real bot grenades (2026-12-03)
- New opt-in scenario `grenade_loadout_spawn_window` (`--grenade-scenario`; workflow inputs
  `grenade_scenario`, default `false`, and `grenades_ref`, default `main`). It runs after the
  matches and before the door scenario. Lane B builds `KTPGrenadeLoadout.sma` from
  `grenades_ref` with `KTP_TEST_MODE=1`, overlays it on the image's production build, and
  writes a `grenade_loadout.ini` that gives every class 2 grenades (the local profile's ini is
  empty, which leaves Loadout inert).
- New diagnostic `KTPGrenadeDrive` (`ktp_gd_run <a|b> <configured>`). Every grenade is a real
  one, thrown by a bot's own AI: no server-side weapon switch reaches a new_bot bot
  (`weapon_*`, `use weapon_*`, through both `amxclient_cmd` and `engclient_cmd`, all tried on
  Lane B and the bot kept its primary), so the drive scans for new `grenade`/`grenade2`
  entities and catches one. It then decides only WHEN the grenade goes off, by pushing its
  `nextthink` forward while holding it and setting `dmgtime`/`nextthink` to now to release
  it; the game's own Detonate path explodes it.
  - Leg `a`: catch any throw, kill the thrower, hold the grenade until he respawns, detonate
    it while Loadout still has him queued. His count must equal the configured count.
    Loadout 1.0.13 counted that detonation as a throw and fails here.
  - Leg `b`: needs a test-mode Loadout (`ktp_grenade_loadout_test_delay`, set to 10 s for the
    leg). Catch a throw made inside the thrower's window, freeze him, hold the grenade until
    the task has run. The count must be configured minus the throws. 1.0.12 refunds the
    throw, and 1.0.13 has no test cvar, so the leg reports `not_exercised` on it.
- Entity scans use reapi `FClassnameIs` and `modelindex != 0`, never `is_entity()`: that one
  makes a CS vtable call, and the first dispatch hung the DoD server on it.
- Judged on the `[GD]` lines plus Loadout's own debug line, by log order: a detonation or a
  throw that lands after Loadout processed the player is `not_exercised`, never a pass.
  `regression` (wrong count) and `pipeline` (the drive broke) fail the run; `not_exercised`
  is printed only, like the door scenario. The scenario watches live post-match play for
  up to six minutes (leg `b` waits for an in-window throw), so the frag-marker scope check
  reads the log only up to the scenario's start, and other post-match counters in a run that
  asks for it are not comparable with a normal run.
- Why Lane B and not Tier 2: the Tier 2 server has no connected client, so nothing there can
  throw a grenade (`test_practice_mode_grenade_refill.py` says the same about the natural
  detonation chain). Lane B is the only lane with players.
