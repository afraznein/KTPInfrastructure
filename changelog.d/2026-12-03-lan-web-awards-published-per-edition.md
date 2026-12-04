### `lan-web`: the awards board's publish switch is per edition (2026-12-03)

`stats_published` became one row per edition in 0029; `awards_published` was still a single row,
and `tools/reset_for_event.py` turns every publish switch off, so resetting the site for the next
event would have unpublished the 2026 awards board on the archive.

`awards_published` joins `PER_EDITION_FLAGS`: the flag lives at `awards_published:<edition>`. The
weekend awards board reads the row of the edition the request names, the staff switch writes the
running edition's row (the staff page now labels it with the edition), and the reset tool turns
off only the running edition's row. The old single row is no longer read or written.

Migration `0035_awards_published_per_edition.sql` copies the single row's current value onto
`awards_published:philly-2026`, the only edition with an awards board, and keeps the old row for
a rollback. Apply it before the deploy: until then the 2026 board reads as unpublished.
