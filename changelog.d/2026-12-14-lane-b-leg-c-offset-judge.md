### tests: Lane B grenade leg c matches samples by index, not by logged offset (2026-12-14)

- `tests/e2e_stats/grenade_loadout_scenario.py`: `judge_leg_c` compared the logged offsets exactly
  against `(0.0, -1.0, 0.1, 0.5)`, but KTPGrenadeDrive prints them with Pawn's `%.2f`, which logs the
  0.5 s control as `offset=0.49`. A complete measurement was judged `not_exercised (4 of 4 samples
  were taken)` and asserted nothing. Samples now match by their `sample=` index, and each logged
  offset must sit within 0.02 s of its slot. A missing sample still fails.
- `tests/e2e_stats/test_grenade_loadout_scenario.py`: the four real SAMPLE lines from Lane B run
  48629629565 judge `ok`; dropping any one of them is `not_exercised`; a lost sample and a lost
  control are reported as such.
