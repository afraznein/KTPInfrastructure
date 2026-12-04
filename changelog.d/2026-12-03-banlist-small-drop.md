### `scripts`: ban-list shrink floor lets a drop of up to two rows through (2026-12-03)

`ktp-render-banlist.sh` refused any drop over 25%, so on a short list a single
revoke or expiry was refused every minute until someone ran it with
`--allow-shrink`, and a new ban in the same render was held with it. A drop of up
to `KTP_BANLIST_SMALL_DROP` rows (default 2) now always publishes; the percentage
applies only to larger drops. A drop to zero from a non-empty list is still
refused, so a one-row list going empty still needs the flag. Install owed on the
data server.
