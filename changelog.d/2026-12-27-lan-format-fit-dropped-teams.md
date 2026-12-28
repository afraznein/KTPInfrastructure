### LAN site: dates that do not fit the format, dropped teams, late draw changes (2026-12-27)

- When an edition's dates do not include every day its weekend format uses, the evening Play-in
  now falls back together with the group timetable. Before, the two could overlap on the same
  servers. Staff see which day is missing on `/schedule` and `/admin/terms`.
- A team marked as dropped keeps its results and the playoff seed it earned. Its series are
  forfeited when the bracket is drawn, and later ones as soon as the opponent is known, with no
  second press. Staff see DROPPED beside its name on `/bracket`, and "Not dropped" on the rosters
  page takes back a mistake.
- Those forfeits do not stop staff from regenerating the bracket before any series is played.
- The active group draw cannot be changed once a group match has a result.

No migration.
