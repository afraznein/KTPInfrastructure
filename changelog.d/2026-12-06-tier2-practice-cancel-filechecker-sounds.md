### Tier 2: practice-mode match cancel and FileChecker sound entries (2026-12-06)

- New `tests/integration/test_practice_mode_match_cancel.py`: enter practice, put
  KTPMatchHandler in pre-start, check practice hands `mp_timelimit` to the match
  without restoring it, cancel the match before it goes live, and check practice's
  handoff watch restores `mp_timelimit`. It uses the KTPPracticeMode test build's
  enter, exit and state commands (1.4.12+), skips until that build is staged, and
  is baselined in `skip_baseline.json`.
- New `tests/integration/test_file_checker_sound_entries.py`: loads the same player
  sounds into `ktp_file.ini` prefixed with `sound/` and then bare, beside one model
  control, and reads FileChecker's per-map coverage line. Prefixed sounds must match no
  resource and bare ones must. Skips until the runner's FileChecker is 2.11+, and is
  baselined. The client half (a modified sound producing an embed) needs a real client.
- The ban-on-reconnect baseline entry now names the KTPAdminAudit build that adds
  its hooks (2.11.1+test) and the `PLUGINS_TESTMODE` move it needs.
