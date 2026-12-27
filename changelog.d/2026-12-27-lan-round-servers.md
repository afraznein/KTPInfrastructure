### LAN site: a round's servers in one press, and no server twice (2026-12-27)

- Staff can give every match of a round a server with one button, on `/schedule` and `/bracket`.
  It fills matches that have none, in order, with the lowest free server, and messages both
  captains of each. Pressing it again changes nothing.
- A server that already holds an unfinished match at that time is refused, and the page names the
  match. Reporting that match, or taking it off the server, frees it, so one match can still be
  moved when a server dies.

No migration.
