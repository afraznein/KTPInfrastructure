### `scripts`: a manifest rebuild keeps the manifest's own settings (2026-12-23)

`build-game-files-manifest.py` rebuilt `_meta` from scratch and dropped
`trailing_search_scan` and `shadow_search_scan`, which are set by a person and cannot be
derived from the game tree. A rebuild could therefore change either one with nothing in
the output saying so, and the install gate did not compare them.

- The generator carries both over from the baseline. With no readable baseline it exits
  before connecting and requires `--trailing-search-scan` and `--shadow-search-scan`.
- Both values, old and new, print on every build and every install. A change is listed in
  the scope diff, which no longer says "no change" over it.
- `install-game-files-manifest.py` refuses a changed setting unless
  `--accept-trailing-search-scan` or `--accept-shadow-search-scan` names the new value, and
  rejects a candidate whose value is not a JSON boolean.

No setting is changed by this, and no manifest was built or installed.
