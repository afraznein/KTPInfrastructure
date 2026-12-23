### Tests: the stats gate is checked against a real site build (2026-12-22)

- Two lan-web tests that compare the stats gate with the real built pages were skipped in CI, because CI
  never had a build. One had been broken since `STATS_BLOCKS` was removed, and the 2025 one read a page
  that no longer carries a board. They now build the site into a temp folder, so they always run.
- `sites/wsdod/tests` was run by no workflow. The lan-web job now runs it, and a `sites/wsdod` change
  triggers that job.
- `SCHEMA_26_SHOT_HITGROUP_AND_REWIND.md`: rewind flags are 0-255, with bit 7 described.
- `LIVE_SCRIPT_INVENTORY.md`: the Tier 2 drift checker is re-pinned, and `app/event_format.py` has a row.

Tests and docs only. Nothing to deploy.
