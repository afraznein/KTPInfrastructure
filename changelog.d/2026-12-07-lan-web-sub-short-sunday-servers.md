### lan-web: staff substitute mark, short-roster badge for staff and captains, Sunday sized by servers, the database's clock named (2026-12-07)

- `/admin`: the add-player form can mark a substitute (refused together with captain), the roster shows
  SUB, and the action log line ends "(sub)".
- The "short (k of N)" badge from `LAN_MIN_ROSTER` now also shows on `/admin/registration`, the
  captain's page and the team page, not only `/teams`. Approval is still allowed at any size.
- Sunday's plan for the live field is held to the edition's server count (`stations.capacity()`), as
  Saturday's already was. A championship round wider than the servers plays in waves. The hand-built
  10-12 team clock stands while the servers cover it; the 12-team clock runs six matches at once, so on
  five servers the same matches are re-timed. A what-if for another field size is still sized by PCs.
- `/admin/registration` says which zone the database stamps its times in, read from the database
  (`@@session.time_zone`, the system zone, and the current UTC offset), or that it could not be read.
