### `ktp-lan-traffic` never reads one rotated file twice (2026-12-13)

`scripts/ktp-lan-traffic.py` could count a log file twice with no error. If logrotate renamed
`log` to `log.1` after the run read `log` but before it opened `log.1` by name, the run read the
same file again, and the stored day was replaced with doubled views. It now skips any file whose
device and inode it already read in that attempt, and reads everything again when the live log
was renamed during the read. If the logs rotate on every attempt, that run replaces no stored day.
Both timers are `Persistent=true`, so after the box is down over midnight they fire together at
boot; that is when this could happen.

The `ktp-lan-traffic.service` comment now says what systemd does with `StateDirectory=`: it sets
the directory to root 0755 on every start, and creates a missing `/var/lib/lan-web` as root too.
Nothing is installed by this change.
