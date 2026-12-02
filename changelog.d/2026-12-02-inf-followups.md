### Spent one-shots deleted; live-script inventory re-pinned from a host read (2026-12-02)

- Deleted as spent: `scripts/ktp-kernel-update.sh` (already removed from all
  five game hosts), the data-server kernel-reboot pair
  (`ktp-scheduled-kernel-reboot.sh`, `ktp-post-reboot-verify.sh`,
  `systemd/ktp-kernel-reboot.{service,timer}`) and `scripts/stage-mp-logecho.py`.
  `stage-mp-logecho.py` leaves the freshness-guard list in
  `tests/unit/test_fleet_script_freshness.py`, the two kernel-reboot producers
  leave `ktp_alert_routing.PRODUCER_LANE`, and their README and runbook entries
  go with them.
- `docs/LIVE_SCRIPT_INVENTORY.md` is re-pinned from a read-only hash of every
  data-server path after the 2026-12-01 installs: rows whose live md5 equals
  `main` lose `SUPERSEDED`, both `UNVERIFIABLE-PIN` rows close, installed files
  that were never inventoried are added, `hltv-api.py` pins the current example,
  the kernel-reboot pair becomes `RETIRED`, four `RETIRED` support-web rows pin the
  blob the box actually holds, and the game hosts gain `ktp-log-rotation.sh` and
  lose `ktp-kernel-update.sh`.
- `/opt/ktp-backup.sh` is recorded as DRIFT, with how it differs from
  `scripts/ktp-backup.sh.example` written down in the inventory. The live file
  is unchanged.
