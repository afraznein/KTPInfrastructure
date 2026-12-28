### Alerting gaps

- `ktp-data-server-health.sh`: reports `systemd-alert-page=undelivered` when
  `ktp-systemd-alert.py` could not post a unit-failure alert. The alert script already
  logged the failure to `/var/log/ktp-systemd-alert-failed.log`; nothing read it. The
  item clears after six hours (`SYSTEMD_ALERT_FAILED_SEC`).
- `fleet-audit.yml`: a failed `promote` job is posted even when the notice for that run
  already went out. Before, that case was silent and the next run repeated old news.
- `ALERT_COVERAGE.md`: rows for `ktp-match-retention.timer` and the retired
  `ktp-wave-sweep.timer`, and a test that every timer unit in the repo has a row.
- `ktp-telemetry-export.py`: read the database credential from the option file.
