### `lan-web`: captains can withdraw or hand over, players can leave, pending teams open for their own players (2026-11-30)

Three self-service ways off a roster on `/register`, all in the current edition and only
while registration is open. A captain hands the captaincy to a rostered player who has a
Discord login, in one statement over the whole roster so the team always ends with one
captain. A captain withdraws the team by typing its name; the team is deleted and its
roster and invites cascade, matching staff's team delete, so every player is free to
register again. Withdrawing is refused once the team is seeded or in the schedule or
bracket, which staff handle. A non-captain player leaves after ticking a confirm box; a
captain is told to hand over or withdraw first. Each action writes `team_withdraw`,
`player_leave` or `captain_hand_over` to `lan_admin_audit` in the same transaction, written
only if the row it describes still exists, and a removed player's paid mark and who set it
are copied into the log row. No migration.

`/team/<id>` no longer 404s for the players of a team awaiting approval: the nav's team
link opens the page, stamped as awaiting approval, for that team's players and for staff.
Everyone else still gets a 404, and a past edition's team stays closed.
