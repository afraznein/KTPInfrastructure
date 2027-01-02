### config + analytics: the 2026-12-31 map list, and tick values on the right flags (2027-01-01)

- `config/local/ktp_maps.ini` is a fresh copy of the owner's file: Catania A8, Chimelle B1C and Salerno A5.05
  join, the three Anjou entries leave. Their configs are copied into `config/local/dod-configs/`.
- **`map_scoring.json` put most maps' tick values on the wrong flags.** The generator read the config string as
  reversed HUD order. Digit N pays the Nth `dod_control_point` in the map file, and that order differs per map.
  `ktp_railyard.cfg` and the three new configs say so in their own comments. The `maps` entries now keep the
  raw strings as `config_digits_*`; `maps_by_name` keeps `tick_value_*` in HUD order, through a new
  `scoring_digit_order` per map read from the `.bsp`. Nothing reads these values today, so no report changes.
- `map_flag_facts.json` and `map_spawn_ownership.json` gain the three maps, read from their `.bsp` files. All
  three author every flag neutral, so `spawn_ownership.toml` needs no entry.
- No coefficients were added: there are no halves to fit. Such a map prices on the league prior and the report
  says `uncalibrated_baseline`; `tests/unit/test_reports_on_unlisted_maps.py` holds that for every listed map.
- `SCHEMA_VERSION` and the coefficient tables do not move.
