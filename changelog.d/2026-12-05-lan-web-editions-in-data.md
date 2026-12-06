### lan-web: the event tables carry their edition, and the reset tool is retired (2026-12-05)

- Migration `0038_event_tables_per_edition.sql` adds `edition` to `lan_schedule`, `lan_bracket`,
  `lan_veto`, `lan_result_audit`, `lan_stations`, `lan_streams`, `lan_awards`, `lan_photos` and
  `lan_demos`. Existing rows backfill as `philly-2026`, then the default is dropped, as 0020 did
  for teams. The bracket key, the veto step and the award slug are now unique per edition.
- Event-state settings are stored per edition (`<name>:<edition>`, as `stats_published` already
  was): the four schedule and results publish switches, both polls, the skipped map, the draw,
  the frozen playoff seeding and the final placements. The migration copies the current values
  onto `philly-2026` and keeps the old rows.
- Generating Saturday matches and the bracket delete and rewrite only the running edition's rows,
  and the result locks look only at its bracket. Every read, report, forfeit, undo, veto,
  station, stream, award, photo and demo query is scoped the same way.
- `/api/photos`, `/api/demos` and `/api/awards` take `?edition=`. With no parameter they answer
  for the running edition. A past edition's awards come back read-only. The static archive page
  passes its own edition, so `/2026/` keeps its photos, demos and awards after the switch to 2027.
- `/admin` names the edition its event controls act on.
- `tools/reset_for_event.py` is retired. It now prints why and exits 2 without touching anything.
  It is kept as a stub so the next deploy overwrites the old deleting copy on the server.
