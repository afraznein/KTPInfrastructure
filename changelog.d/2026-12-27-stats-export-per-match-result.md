### `ktp-stats-export.py`: a match counts as sent only when the site says it stored it (2026-12-27)

The exporter marked every match of a chunk as sent on any 2xx and never read the
reply. The site stages matches one by one, so a match it could not store was
marked as sent and never posted again.

- Only a match the reply reports as `staged` or `unchanged` is marked as sent. One
  missing from the reply, or a reply that does not parse, is sent again and fails
  the unit.
- A refused match is retried on the next two ticks, then at doubling gaps up to 12
  hours, or at once when its content changes. One the site marks `retryable: false`
  is retried daily and fails the unit once per payload, not on every try. The
  record is `/var/lib/ktp-stats-export/refused.json`; deleting it costs one early
  retry.
- A 500 is read the same way, so the matches it did store are not sent again. If the
  reply carries `correlationError`, the whole chunk is sent again, as before.
- A tick with only waiting matches still posts the heartbeat.

Three more in the same script:

- The 48-hour window picks matches, not halves. The first half used to leave the
  window before the second, so the last send of a match carried one half and the
  second half's start time. When a match is first sent does not change.
- `sent.json` keeps only the matches still in the window.
- The database credential is read from an option file.

No order against the site change: a site without `retryable`, which answers 200 with
a rejection, works too. Takes effect when the script is installed on the data server.
