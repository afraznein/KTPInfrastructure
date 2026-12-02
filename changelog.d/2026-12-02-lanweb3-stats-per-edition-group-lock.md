### `lan-web`: stats publish per edition; group results lock once the bracket is drawn (2026-12-02)

`stats_published` is now one `lan_settings` row per edition (`stats_published:<edition>`).
lan-web reads only the running edition's row; every other edition's stats are its published
record. The site gate strips only the running edition's stats blocks, and that list now comes
from `build_site.py`'s `OWNED` map, written to `dist/assets/stats-blocks.json` (an owned block
is gated unless listed in `EVENT_BLOCKS`). Without that file, the running edition's pages lose
every data block but `#editions`. `/api/stats/match/<key>` and the per-match
`/api/awards/candidates` follow the same past-edition rule the match reports already used. The
staff toggle writes and audits the running edition's row, and the admin page names the
edition. `tools/reset_for_event.py` now turns that row off with the other switches.

Migration `0029_stats_published_per_edition.sql` copies the single flag's value to
`philly-2026`, `denver-2027` and any edition with a team, so the running edition reads what it
read before. It leaves an existing row alone and keeps the old row for a rollback.

Group results: once the bracket is drawn, only staff can report or edit a group result, and a
staff edit then also writes a `schedule_result_after_bracket` staff-action row in the same
transaction. Captains' writes carry the lock in the SQL, so a report racing the draw does not
land. Staff no longer need a roster row to report. A level group score is refused (ruleset
§1.10), and a bracket series cannot be reported with both sides at the win count.
