### build: `make publish-latest` drops files a rebuilt image stopped delivering; Tier 2 checkout on v6 (2026-12-06)

- `Makefile` `publish-latest`: a file listed in `artifacts/latest/`'s old `.extracted-by-<container>`
  manifest and missing from the new one is removed from `latest` before the overlay. Components not
  rebuilt, the other image in a shared directory (`ktpamx/modules`) and unmanifested files
  (`SOURCE_SHA*`) are untouched; a manifest line that is absolute or climbs out with `..` is ignored.
- `tier2-integration.yml`: the three `actions/checkout@v4` steps move to `@v6`. The `ktp-tier2`
  runner reports version 2.338.2, the same release as `ktp-ops`, which already runs `checkout@v6`.
- `docs/TECHNICAL_GUIDE.md`: the retired `fc_exactweapons` cvar is gone from the example config.
