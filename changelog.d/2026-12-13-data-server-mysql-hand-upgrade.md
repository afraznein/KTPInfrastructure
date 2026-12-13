### `ops`, `scripts`: MySQL leaves unattended upgrades on the data server (2026-12-13)

Per the operator's ruling, MySQL is upgraded by hand in a quiet window. An unattended
MySQL upgrade either restarts the server mid-match or, with the policy-rc.d deferral,
leaves the new package installed over the old running server.

- `ops/data-server/apt/apt.conf.d/52ktp-unattended-mysql-blacklist` (new): adds `mysql-`
  and `libmysqlclient` to `Unattended-Upgrade::Package-Blacklist`. The policy-rc.d
  deferral is unchanged.
- `scripts/ktp-pending-restarts.py`: also posts to ops-daily when a held package has a
  newer apt candidate, with both versions and whether the candidate is a security update.
  Skipped when the drop-in is not installed.
- Docs: the hand-upgrade runbook in `DATA_SERVER_CONFIG_TRAPS.md`; `ALERT_COVERAGE.md` row.
- Tests: `test_unattended_mysql_hold.py`, and held-upgrade cases in `test_pending_restarts.py`.
- Not applied by this change; install steps are in the PR.
