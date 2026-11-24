### match report: where grenades went off, as a spatial layer (schema 49, 2026-12-30)

- `spatial_layers.layers` gains `grenade_detonations`: cells on the fine grid (`detonations`, `team1`, `team2`,
  `frag`, `stick`) and one point per detonation (half, game clock, grenade kind, thrower's side, x, y).
- The position is the `removed` row of `ktp_grenade_entity_events`. Measured on `1795405573-DAL1`: 542 of 601
  removals sit at the 5.0 s fuse after the thrower's nearest earlier throw; the rest are a pick-up and re-throw.
- The published report carries it as `spatial.grenade_detonations` (contract v1.24.0). Points are unattributed:
  no thrower id, the same rule as the kill and death hotspots.
- `report_service.build_season_spatial` pools the cells per map. The season level carries cells only, no points.
- A report built before schema 49 has no such layer. Stored reports keep their schema until they are regenerated.
