### Tier 2: ReAPI hookchain lifetime across map changes; KTPWitness 1.10.0 (2026-12-05)

- KTPWitness 1.10.0 adds a hookchain probe: `RH_SV_Rcon` handlers registered in
  `plugin_precache` and in `plugin_init` that count one marked rcon, pre and post
  `RH_Host_Changelevel_f` handlers, and rcons around `rh_set_mapname` and a
  queued `restart`.
- New `tests/integration/test_reapi_hookchain_lifetime.py`: after two map changes
  each handler runs exactly once per rcon; a changelevel that goes through never
  runs the post handler; `rh_set_mapname` followed by `restart` reloads the real
  map. The precache case is gated on core build 6070+ and the last two on ReAPI
  `5.29.0.369-ktp`+, all three baselined in `skip_baseline.json`.
