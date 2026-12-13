### `ktp-lan-traffic` creates its own directory and alerts; policy-rc.d finding recorded (2026-12-13)

`scripts/systemd/ktp-lan-traffic.service` uses `StateDirectory=lan-web/insights` instead of
`ReadWritePaths=`. With `ProtectSystem=strict`, a `ReadWritePaths=` entry that does not exist
fails the unit with `226/NAMESPACE` before the script runs, so a fresh install failed every
night until someone made the directory by hand (which is what the live box has). A new
drop-in, `scripts/systemd/dropins/ktp-lan-traffic.service.d/00-ktp-onfailure-alert.conf`,
wires `OnFailure=ktp-systemd-alert@%n.service` like the other data-server units.

`scripts/ktp-lan-traffic.py` no longer exits 2 when logrotate renames or compresses a file
between the listing and the read. It re-lists and reads again. If the logs are still moving on
the last attempt, the vanished file is skipped with a warning and that run replaces no stored
day. While a `.N` and a partial `.N.gz` both exist, only the uncompressed copy is read.

Docs: `REPORT_PIPELINE_INSTALL.md` says how to rebuild the season aggregate with `--force` after
deleting a bad `ktp_web_season_aggregates` revision. `DATA_SERVER_CONFIG_TRAPS.md` records,
from the box's `mysql-server-8.0` maintainer scripts, why `policy-rc.d` must keep deferring
`stop` along with `restart`, and the one leg of a MySQL upgrade that is still unverified.
`ALERT_COVERAGE.md` gets rows for the unit and its timer. Nothing is installed by this change.
