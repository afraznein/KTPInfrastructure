### `lan-web`: the other captain is told about a reported score and can flag it to staff (2026-12-03)

A score reported by one captain is still final at once. What changes is that the other side now
hears about it and has a way to object:

- The other team's captain is DMed when a captain reports a group or bracket result (through the
  existing captain-DM path, which does nothing until `LAN_DISCORD_BOT_TOKEN` is set), and sees the
  reported score at the top of `/schedule` or `/bracket` with a "Flag to staff" button and an
  optional note.
- A flag changes no score. It is stored in the new `lan_result_flags` table, written to the staff
  log (`result_flag`, with the score as it stood and the note), and posted to the staff alert
  channel when the relay is configured. One open flag per team per result; the captain who
  reported a result cannot flag it.
- Open flags show at the top of the staff page with the match, the score as it stands and the
  note. Staff correct the score as they do today and press "Mark resolved" (`result_flag_resolve`
  in the staff log).

Migration `0034_result_flags.sql` adds `lan_result_flags`; apply it before the deploy.
