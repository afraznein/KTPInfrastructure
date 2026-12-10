### scripts: `tick-ab-arm.py` applies or reverts one sys_ticrate A/B arm (2026-12-10)

- `scripts/tick-ab-arm.py`: writes or removes one `sys_ticrate 667` line in one instance's
  `configs/ab_local.cfg` for the hit-registration tick A/B. Dry run by default, `--apply` to write.
  The edit is proven to be a single-line insertion in the file's own line ending, and a revert must
  md5 back to the control. It refuses on an open match in `ktp_ac_match_index`, on a failed rcon
  read, on an armed estimator, and around the nightly restart. rcon is read-only. Backs up to
  `~/tick-ab-backups/` on the host and prints a ledger line. Gated by `ktp_script_freshness`.
- `tests/unit/test_tick_ab_arm.py`: mocked game host, MySQL and rcon; a failed rcon read and an
  open match each refuse before any write.
- `tests/config_parse/test_dodserver_cfg.py`, `scripts/README.md`: the ruled exception to the
  1500-with-`-absgrid` pin for the A/B's 667 arm. No CI behaviour change.
