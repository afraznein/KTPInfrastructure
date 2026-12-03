### `tests`: Tier-2 case for KTPScoreTracker capout recovery (2026-12-02)

`tests/integration/test_score_tracker_capout.py` drives the Final Scores logevent
through KTPScoreTracker 1.1.7's `KTP_TEST_MODE` rcons and covers the award, the
"engine handled it" skip and the gamerules-unavailable skip. The operator ruled a
passing run a precondition for enabling the plugin. It skips until the test-mode
build is staged on the runner and listed in its `plugins.ini`; once the stage
manifest records it, a build that does not answer fails instead.

`KTPScoreTracker.amxx` moves from `PLUGINS_STRICT` to `PLUGINS_TESTMODE` in
`ktp-tier2-stack-drift.py`, and joins `stage-runner.py`'s `TESTMODE_PLUGINS` and
`stage-wave.py`'s `RUNNER_TESTMODE_PLUGINS`. While strict, `sync-runner-stack.py`
would have overwritten a staged test build with the fleet's production build.
`stage-wave.py` now warns when it stages KTPScoreTracker without `--expect-runner`.
