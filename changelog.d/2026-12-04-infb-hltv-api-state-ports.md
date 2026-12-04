### hltv-api: a failed journalctl is an error, 27044 is refused, the log is unbuffered (2026-12-04)

- `/state` returned "process up, not recording" when `journalctl` exited
  non-zero with empty output (for example after losing journal read access). It
  now returns `"error": "journalctl exit N"`, as a timeout already did.
- The port range ends at 27043. `hltv@27044` is stopped on purpose and the
  health check skips it, so a `/restart` for it started a unit nobody watched.
- stdout is line-buffered. journald gets a pipe, so `key=previous` lines could
  sit unwritten for hours or be lost on a restart, and the rotation rule reads
  exactly those lines.
