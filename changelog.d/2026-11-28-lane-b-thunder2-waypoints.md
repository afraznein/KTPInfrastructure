### `lane-b`: a `dod_thunder2` waypoint graph for the door scenario (2026-11-28)

Lane B run 44944134287 reached `dod_thunder2` with the door guard available, then found
no live player 45 s after `addbot allies`. new_bot 0.2.2 ships no waypoints for the map.
The operator ruled on 2026-11-24 that this leg gets reusable `dod_thunder2` waypoints,
not a one-off bot placement.

- `build/lane-b/waypoints/dod_thunder2.json` is a waypoint graph from every allied spawn
  to rotating door 241, through its doorway and out to the north side. It is stored
  format-neutral and generated from the map's own clip hulls.
- `scripts/lane_b_waypoints.py` generates and validates it. `scripts/bsp_walk.py` holds
  the hull-1 queries it uses: standing origin, floor, and step-limited walk.
- `tests/unit/test_lane_b_thunder2_waypoints.py` checks the graph's structure on every
  run, including that the goal can only be reached through the doorway. With
  `KTP_THUNDER2_BSP` pointing at the pinned BSP it also checks that every node stands,
  every edge walks, and every allied spawn reaches a node. Each check is mutation-tested.
- `scripts/lane_b_waypoints.py encode` turns the graph into `dod_thunder2.wpt`, new_bot's
  own binary waypoint format, and `build/lane-b/Dockerfile` installs it in
  `/opt/hlds/dod/new_bot/waypoints/`. The layout was reversed from new_bot 0.2.2's stock
  files (read as data from the pinned archive, none committed): every stock file decodes and
  re-encodes byte-identically. Every node is a plain neutral path node with two-way paths.
- `tests/unit/test_lane_b_wpt.py` holds the committed `.wpt` byte-identical to `encode` and
  checks the codec. The stock round-trip runs only with `KTP_NEWBOT_WAYPOINTS` pointing at
  new_bot's files, and skips without them.

⚠️ Unproven until a Lane B door run: that new_bot loads the file and spawns a bot on the
map, and that the bot stays on the drive's spot rather than walking the graph.
