### Changed

- **The weekly fleet-audit gate reports a health state it cannot read, on every run.**
  A missing, unreadable or empty `health-state.json`, or one with no readable
  `updated_at`, used to be "Nothing new", so the leg that watches the health check
  went quiet exactly when the health check lost its state. The collect step now
  degrades to an empty file instead of `{}`. The test that pinned the quiet
  behaviour is replaced by one per shape, each run twice.
- **`ktp-install-freshness.sh` fails the unit when the relay does not take its post.**
  A failed transition post now exits `3` and writes neither the transition nor
  `last-run.json`, so the next run re-announces, the `OnFailure` drop-in sees a red
  unit, and a relay that stays down ages the stamp into the gap note. It used to warn
  and exit 0 with the stamp already written. Fielding it is a data-server install of
  that script; `docs/LIVE_SCRIPT_INVENTORY.md` marks the row SUPERSEDED until then.
