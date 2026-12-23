### Tier 2 drift check: `hud_observer.cfg` and copies of forbidden configs (2026-12-22)

- `ktp-tier2-stack-drift.py` now reports `hud_observer.cfg` on the runner, as it already did for
  `reservations.ini`. It also reports a copy of either under a suffixed name (`<name>.bak`,
  `<name>.prod-stale-bak`). The backup filter used to hide those. The one-hour grace is unchanged,
  and an alert still carries the path only.
- `sync-runner-stack.py` refuses the same set, from the same definition.
- `docs/RELEASE_CHECKLISTS.md` says how to replace the runner's `hltv_recorder.ini` with the blank
  `config/local` one.

No migration. Deploy: data server, `ktp-install` of `ktp-tier2-stack-drift.py`.
