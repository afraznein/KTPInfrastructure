### lan-web: one way round the site, linked match reports, logged roster removals, venue time zone (2026-12-02)

- The event pages' nav gains Match reports, and Registration and Free agents once
  `LAN_REGISTRATION` is on; the registration pages' nav gains Event pages. `/teams` points at
  team registration for seats and pending teams. The schedule and bracket link the reports, and
  the reports index links back.
- A captain removing a player now writes a `player_remove` row to the staff action log, carrying
  the player's paid mark, in the same transaction as the delete (as leaving and withdrawing
  already did). The remove confirmation says a paid mark goes with the player.
- `LAN_TIMEZONE` (IANA name) sets the zone for page footers and staff Discord posts. Unset keeps
  the fixed UTC-4 "EDT" stamp, so nothing changes until it is configured.
