### lan-web: the calendar, server count and map pool read the edition record (2026-12-06)

The edition record (migration `0032`) now has readers for its dates, venue, server count and
map pool.

- `/schedule.ics` and `/team/<id>.ics` take the edition's name, dates and venue. Group play is
  the day before the last day, playoffs the last day, and any earlier day (a Friday) is an
  all-day entry. Until both dates are recorded the feeds answer 404 instead of serving the
  1–2 Aug 2026 Philly calendar. No venue is written when none is recorded.
- Matches at once on the group day, and the station pickers on the schedule and bracket pages,
  follow the edition's server count, never more than the PCs seat. Unset keeps the PC count.
- The map picker, the veto and the map-skip ballot use the edition's map pool (a `dod_` prefix
  is dropped to match the server names), and fall back to the 2026 list while none is recorded.
- `/admin/terms` refuses a map-pool change once any veto of the edition has a step logged,
  since each veto is replayed against the pool. Reset those vetoes first.

Deploy: lan-web only, no migration. Staff set the dates, venue, server count and pool on
`/admin/terms`.
