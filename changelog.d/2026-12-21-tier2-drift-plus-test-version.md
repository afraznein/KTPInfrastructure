### Tier 2 heartbeat: `+test` plugin versions read, preprod leg off by default (2026-12-21)

- `amxx_version.py` now reads a version carrying `+` build metadata (`1.4.14+test`). It refused
  the `+`, so the drift check reported the runner's test-mode KTPPracticeMode and KTPAdminAudit as
  "cannot order versions (runner ?)" and every heartbeat's drift leg came back inconclusive.
  `stage-runner.py` derives these versions too, instead of falling back to `--version`.
- `ktp-tier2-stack-drift.py`: when the decoder still reads nothing, the version `stage-runner.py`
  recorded in the stage manifest stands in, but only while the runner's md5 equals the recorded
  md5. No record, or a stale one, stays inconclusive.
- `ktp-tier2-heartbeat.sh`: `KTP_TIER2_WATCH_PREPROD` now defaults to `0`. The preprod leg is
  retired and the cron file already set 0, but a hand run (where cron's env lines do not apply)
  re-engaged it and reported its frozen marker as a stopped lane. Set it to `1` to watch a revived
  second lane.

No migration. Deploy: data server, `ktp-install` of `amxx_version.py`, `ktp-tier2-stack-drift.py`
and `ktp-tier2-heartbeat.sh`.
