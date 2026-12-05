### hltv-demo-renamer: an outage longer than a day no longer loses the missed days (2026-12-04)

- The tailer read today's log and yesterday's only if an offset for it existed,
  and deleted older offsets unread. A renamer down from day D to D+2 skipped D's
  tail and all of D+1, stamped a clean read, and the half-hourly cleanup sweep
  then deleted those match demos unrenamed.
- It now walks every day from the oldest undrained offset to today (bounded at
  31 days), reads a day with no offset from its start, holds a day before reading
  it so a failed read is retried, and drains a finished day's partial last line.
  Offsets for ports the host no longer tails are let go.
- `state.json` carries `oldest_unread_log`, and `ktp-demo-cleanup-auto.sh` skips
  while it is set: a fresh stamp says the renamer is reading, not that it caught up.
