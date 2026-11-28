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

⚠️ Not wired into the image yet. new_bot's `.wpt` layout is not documented in this repo,
and the archive comes from a third-party host, so no encoder was written against a guessed
format. Until a `.wpt` built from this graph is installed in `new_bot/waypoints/`, the door
scenario still reports `not_exercised`.
