
### `ktp-data-server-health.sh`: a daily report that was not written alerts (2026-12-28)

- For every installed `ktp-<name>-report.timer` the hourly check wants a non-empty `report-<YYYY-MM-DD>.txt` for
  yesterday in `/var/lib/ktp-<name>-report/` by 08:00 Eastern, and posts `daily-report:<unit>=missing` once when there
  is none and once when the next report arrives. It reads the day in the file name, so neither a unit that looks
  healthy nor a rerun for an old day hides a gap. Only a job that writes one report a day may use that unit name.
- Needs a data-server install of the script. Nothing to restart.
