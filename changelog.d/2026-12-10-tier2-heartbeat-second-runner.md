### `scripts`: the tier-2 heartbeat watches each runner, including the second one before it exists (2026-12-10)

The approved second tier-2 runner (`ktp-tier2-neindataatl-2`, PR #1145) shares the
`ktp-tier2` label and the `tier2-last-run.json` marker with the first. The marker stays
fresh while either runner works, and the listener count matched the first runner's path
only, so a dead second runner was invisible to `ktp-tier2-heartbeat.sh`.

- `KTP_TIER2_RUNNERS` lists every runner as `name:dir[:optional]`. Each one gets its own
  listener count, its own `systemctl is-active` on its runner unit (read from the runner's
  `.service` file when `svc.sh` wrote one), and its own last-job age from the newest
  `_diag/Worker_*.log` (a runner with no job yet is dated from its `.runner` file).
- An `optional` runner is skipped until its `.runner` file exists, so the second runner is
  declared now and pages nothing before its install, or after an uninstall.
- New headlines: `runner service down: <name>` (outranks a failed leg, which it causes) and
  `runner has not taken a job: <name>` (default threshold 72h, `KTP_TIER2_RUNNER_MAX_AGE`).
  A fault on any runner adds `,<name>[...]` to the state key, so each runner transitions and
  recovers on its own. A healthy runner adds nothing, so the upgrade alone does not alert.
- `KTP_TIER2_LISTENER_PATTERN` and `KTP_TIER2_EXPECTED_LISTENERS` still apply to the first
  runner; every other runner expects one listener at `<dir>/bin/Runner.Listener`.

Nine new cases in `scripts/test-tier2-heartbeat.sh` (16 to 16i) with a stubbed `systemctl`
and per-runner fixture directories. They fail against the previous script.

**Deploy (data server, as root):** install `scripts/ktp-tier2-heartbeat.sh` to
`/usr/local/bin/` and `scripts/ktp-tier2-heartbeat.cron` to `/etc/cron.d/ktp-tier2-heartbeat`.
