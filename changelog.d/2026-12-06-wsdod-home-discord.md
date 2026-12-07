### sites: the WSDoD home page leads with the Discord and points at last year (2026-12-06)

- `design/prototype.html`: the Philly 2027 hero's main button is now "Join the WSDoD Discord for
  announcements", using the invite the page already links. Register a team, Free agents, Teams and News
  stay, as secondary buttons. A line under them links "See Philly 2026: results, stats, photos" to
  `/2026/`. Both come from the edition data (`discord_cta`, `record`), so the masthead stays data-driven.
- The public Staff block and the shared header are unchanged.
- `tests/test_build_site.py`: the home page's Discord button is the only primary one and uses the page's
  own invite, the record line points at a built `/2026/`, and the Staff block is still there.
