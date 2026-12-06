### lan-web: the nightly report batch reads assists and cap breaks from the match record (2026-12-06)

- `app/report_build.py`: assists come from `hlstats_Events_PlayerPlayerActions` (action `assist`) and cap
  breaks from `hlstats_Events_PlayerActions` (action `cap_break`), both keyed by the match id. The batch no
  longer reads `hud_kill_assists`, `hud_kills` or `hud_flag_events`, which only a post-event HUD load ever
  filled and which count warmup.
- A stats database with no `hlstats_Actions` row for one of those actions has never recorded it, so the
  report marks that metric unavailable (`—` on the page, no column on `/stats`) instead of writing zeros.
  The dry run names it.
- `docs/runbooks/LAN_MATCH_REPORTS.md`: a before-the-event step to apply KTPHLStatsX migrations 003 and 004
  to the LAN stats database.
