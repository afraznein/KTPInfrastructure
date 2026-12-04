### `lan-web`: check-in is closed until staff open it (2026-12-03)

Check-in worked the day the site went up, months before the event. It is now closed by default and
opens only when staff press "Open check-in" on `/checkin`; the switch is stored per edition in
`lan_settings` (`checkin_open:<edition>`) and each press is a staff-log row (`checkin_open`,
`checkin_close`). While closed, `POST /checkin/me` and `POST /checkin/team` record nothing: a
browser form returns to the page with the reason, a JSON caller gets a 409.

A player's first check-in stands. A second press, or the captain's team confirm, never moves the
time, and the page shows "You checked in at 6:42 PM MDT on 12 Jun" in the configured LAN time zone
in place of the button. New check-in times are written in UTC by the app rather than with the
database's `NOW()`, so the receipt does not depend on the database session's zone.

On a phone the check-in board stacks one team per block, so the team status that sat off-screen at
390 px is on screen. No migration.
