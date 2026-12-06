# tools

Workstation helpers that are not part of any deploy. Nothing here runs on the fleet or in CI.

| tool | what it does | needs |
|---|---|---|
| `mdlrender.py` | Library: loads GoldSrc studio models (`.mdl`) and sprites (`.spr`) and renders them textured and shaded, for comparing a shipped asset against a player's copy. `load_mdl()`, `Camera(eye, target, fov_y)`, `render()`, `load_spr()`, `composite_spr()`. | Python 3, numpy, Pillow |
| `sync-hudobserver-upstream.sh <dir>` | Clones or fast-forwards a read-only checkout of Jimmy's `DoD-hud-observer` and prints the new commits and the plugin version. | bash, git |
