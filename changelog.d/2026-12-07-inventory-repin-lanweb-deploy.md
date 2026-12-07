### docs: live-script inventory re-pinned after the 2026-12-07 lan-web deploy (2026-12-07)

- `docs/LIVE_SCRIPT_INVENTORY.md`: a read-only `md5sum` on the data server after the lan-web deploy from
  `fb3ad2c859` closed the nine lan-web rows marked `SUPERSEDED` during wave 8, plus `ktp_hostkeys.py` and
  `ktp-credential-carrier-purge.sh` (installed 2026-12-06). Each now pins the last commit to touch its path,
  whose blob equals the live file. 26 installed lan-web modules that had no row got one.
- `ktp-render-banlist.sh`, `ktp-stats-export.py` and `ktp-tier2-stack-drift.py` stay `SUPERSEDED`: the box
  still holds the pinned blob, so each needs an install, not a re-pin.
