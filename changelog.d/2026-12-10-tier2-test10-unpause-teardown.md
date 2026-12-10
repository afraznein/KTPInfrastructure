### Tier 2: test_10 no longer leaves the server paused, and a paused start fails the test (2026-12-10)

- `test_10_tech_pause_emits_no_discord_traffic` paused the server through
  `amx_ktp_test_tech_pause` and never unpaused. `amx_ktp_test_reset` does not touch the
  pause, and a paused engine still answers rcon but runs no AMXX task, so the next tests
  ran frozen until the 60 s tech pause expired on its own. CI logs show the cost:
  `advance_live` warned "engine is most likely paused" in test_11, the scrim test and the
  12-man test, the scrim "no Discord POSTs" assertions passed because nothing could post,
  and test_11 and the 12-man routing test failed into their xfails.
- test_10 and test_11 now take an `unpause_after` fixture that calls
  `amx_ktp_test_tech_unpause` and asserts the pause cleared.
- The autouse pre-test reset reads `amx_ktp_test_get_state` and fails any test that
  starts with `p=1`, after unpausing so one leak costs one red test. It remembers the
  node id, so a `--reruns` retry fails too instead of starting clean and going green.
- Dropped test_11's xfail: it passes once it no longer starts paused, and the xfail
  also swallowed the new guard's setup failure.
- Corrected the conftest comments that said a paused engine answers no rcon.
