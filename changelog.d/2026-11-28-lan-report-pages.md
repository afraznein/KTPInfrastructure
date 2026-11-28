### `lan-web`: nightly match reports, gated on stats_published (2026-11-28)

`tools/build_lan_reports.py` builds a LAN day's match reports (box score, weapons, duels)
from `hlstatsx_lan` through `scripts/build_public_report_v1.py`, once per day after the
last match, and refuses while any match is live. Reports land in two new `ktp_lan` tables
(migration `0022_match_reports.sql`) and show on `/reports/`. Every report route checks
`stats_published` before it reads anything; staff see a new day as a preview and release
it with the tool, and the public sees released days once stats are published. Assists
come from the per-kill assist feed, and a name the report's name check rejects falls back
to a generic label instead of failing the match. `site_gate.py` now withholds the stats
board for the edition `LAN_EDITION` names instead of a hard-coded `philly-2026`. Runbook:
`docs/runbooks/LAN_MATCH_REPORTS.md`.
