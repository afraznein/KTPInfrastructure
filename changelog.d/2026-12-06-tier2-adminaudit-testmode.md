### scripts: KTPAdminAudit runs as a test-mode build on the Tier 2 runner (2026-12-06)

- `ktp-tier2-stack-drift.py`, `stage-runner.py` and `stage-wave.py` now list `KTPAdminAudit.amxx` with the other `KTP_TEST_MODE` plugins, so the runner sync no longer overwrites its test build with the fleet's, and the ban-on-reconnect case can run once that build is staged (AA-M08, KTPAdminAudit#16).
