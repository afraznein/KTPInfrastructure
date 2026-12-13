### data server: rotate the MySQL slow log (2026-12-13)

New `scripts/ktp-mysql-slow-log.logrotate`, for `/etc/logrotate.d/ktp-mysql-slow-log`. The slow
log sits in the datadir (`/var/lib/mysql/neindataatl-slow.log`), outside the packaged
`mysql-server` stanza's `/var/log/mysql/*log`, so it had never been rotated and had reached
411.6 MB. Weekly, 8 kept, compressed with `.1` left plain, rotated as `mysql`, and early past
256 MB. The postrotate runs `FLUSH SLOW LOGS` over the root socket, which reopens only that
log. Not installed by this change.
