### lan-web: pages fit a phone again (2026-12-22)

- A phone check at 390, 360 and 320 px found pages wider than the screen. Fixed on teams, free agents,
  the home field list, the weekend-format form on the schedule, and the staff pages for rosters,
  registration, free agents, staff access, identity, Steam check and logs.
- In the header, the team link and "sign out" are now separate full-height tap targets. They were 16px
  lines touching each other.
- Score, schedule and stats-filter boxes use 16px text on phones, so iPhones no longer zoom in on them.
- The Captain DMs page stacks each row, so the reason and what to do are visible without
  scrolling sideways. The ballot wraps long team names instead of pushing the rank box away.
- The "Paid" label is readable (dark text on green), and the archive bracket no longer tells touch
  users to hover.

No migration. Deploy: lan-web, plus a rebuild and install of the static site.
