### Tier 2: drop six skip-baseline rows that now pass (2026-12-10)

- `tests/integration/skip_baseline.json` no longer lists the two map-change task
  cases, the precache-to-plugin_init case, the ReAPI precache hook case, the
  practice-mode cancel case and the AdminAudit ban-on-reconnect case. Each passed
  in six consecutive green Tier 2 runs on main, and the harness flagged each one as
  "Baselined skip now PASSES". A skip of any of them now fails the run.
