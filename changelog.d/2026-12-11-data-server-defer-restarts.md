### `ops`, `scripts`: security upgrades no longer restart KTP services on the data server (2026-12-11)

Per the operator's ruling, security packages keep installing unattended, but MySQL
and the KTP services wait for a restart the operator schedules. On 2026-12-08 the
mysql-server upgrade restarted MySQL through its own maintainer script, which the
needrestart pin does not cover, and on 2026-12-09 a libc upgrade restarted the HUD,
lan-web, the profile aggregator and the CI runners, which it did not list.

- `ops/data-server/needrestart/conf.d/50-ktp-no-auto-restart.conf`: adds `lan-web`,
  `hud-observer(-web)`, `ktp-profile-aggregator` and `actions.runner.*`.
- `ops/data-server/policy-rc.d/policy-rc.d` (new): answers 101 to start, stop,
  restart and upgrade of the units in that drop-in, so package scripts defer them
  too. Fails open if the drop-in is missing; `KTP_ALLOW_SERVICE_RESTART=1` overrides.
- `scripts/ktp-pending-restarts.py`, `scripts/systemd/ktp-pending-restarts.{service,timer}`
  (new): daily `needrestart -b`, posts to ops-daily when deferred units, a kernel,
  microcode or `/run/reboot-required` are pending.
- Tests: `test_policy_rc_d.py`, `test_pending_restarts.py`, and the pin test's lists.
- Docs: `DATA_SERVER_CONFIG_TRAPS.md`, `ALERT_COVERAGE.md` timer row.
- Not applied by this change; install steps are in the PR.
