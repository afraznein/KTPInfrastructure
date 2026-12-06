### lan-web: roster lock, new-team cutoff and the seeding minimum (2026-12-06)

Builds rulings G17 (a) and G19 (b).

- Rosters lock on their own time: the edition record's roster lock, else `LAN_ROSTER_LOCK_AT`
  (ISO 8601 with an offset), else midnight of the event's first day on the venue's clock.
  Until then a captain can still invite, remove, hand over and rename, and an invite link still
  works, after registration has closed. With no lock and no start date known, closing
  registration still closes rosters, as before.
- New teams are refused from the event's start, even with registration open.
- `LAN_MIN_ROSTER` (default 6; 0 turns it off) is the number of players a team needs to be seeded and drawn. The
  seeding ballot, the seed computation and a new draw take only public teams that have it.
  Staff can still approve a team of any size, and it still checks in and shows on event pages.
- `/teams` marks such a team "short (k of N)".

Deploy: lan-web only, no migration. Optional env: `LAN_ROSTER_LOCK_AT`, `LAN_MIN_ROSTER`.
