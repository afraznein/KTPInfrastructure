### CI: Tier 2 skips merges that cannot affect it (2027-01-01)

- A push to `main` now asks `scripts/tier2_relevance.py` the same question a PR does. The suite is skipped only when the
  push lands one commit and no changed file is on the relevance list. A first push, a force push, several commits, an
  unreadable history or a failed decision job all run it.
- A skipped push reports `integration (not run)` from a hosted runner, has its own concurrency group, and writes no
  heartbeat marker, so it cannot cancel, delay or stand in for a nightly run. PR and nightly behavior are unchanged.
- `scripts/preflight.py` says when the suite did not run on the commit it clears.
- The nightly is now the backstop for an indirect break in a skipped merge.
