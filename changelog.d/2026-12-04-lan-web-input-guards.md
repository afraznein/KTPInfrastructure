### lan-web: inputs, uploads and Discord messages the second code pass found unguarded (2026-12-04)

- The Friday draft-pool export reads only the running edition's check-ins.
- An award ballot accepts only an id on that award's ballot.
- A photo or demo whose file could not be placed loses its row; the public lists skip rows that
  never got a file; a half-written zip is removed; spool files older than an hour are swept at
  startup.
- Staff-typed team names, tags, aliases and staff labels are cut to their columns; group scores
  are bounded to 0-9999 and series scores to 0-99; a Discord sign-in that failed or was
  cancelled no longer returns a raw 500 or bounces straight back to Discord, it lands on `/me`
  with a message.
- Links in staff alerts and DMs are built on `LAN_WEB_BASE_URL` when it names a real host,
  instead of the request's Host header. Set it to the public https URL in `/etc/ktp/lan-web.env`;
  a loopback or empty value keeps the old behaviour.
- Typed text in staff-channel messages and DMs has Discord markdown escaped.
- The captain DM page says "in a server with the bot" rather than "reachable", explains that
  closed DMs cannot be seen in advance, and lists DMs Discord refused in the last 48 hours
  (new table `lan_dm_failures`, migration `0037_dm_failures.sql`).
- A captain hand-over that races the incoming player's exit no longer leaves the team without a
  captain.
- A non-numeric Discord id on the staff add-player form is a 400 instead of being dropped.
- Photo removal requests are capped at five per account per hour.
- The player identity page's history matches the player's target exactly.
- Two identity edits that reported any database error as "another player took that value" now
  say so only for a duplicate.
