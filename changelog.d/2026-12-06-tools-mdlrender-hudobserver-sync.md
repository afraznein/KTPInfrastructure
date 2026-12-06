### tools: GoldSrc model renderer and the HUD-observer upstream sync move into the repo (2026-12-06)

- `tools/mdlrender.py`: textured, shaded software renderer for `.mdl` and `.spr` files, used to compare a
  shipped asset against a player's copy. It lived only on one workstation.
- `tools/sync-hudobserver-upstream.sh <dir>`: keeps a read-only checkout of `DoD-hud-observer` and reports
  what moved. The checkout directory is now an argument; the old copy cloned next to itself.
- `tools/README.md` lists both. Neither runs on the fleet or in CI, and no deploy is owed.
