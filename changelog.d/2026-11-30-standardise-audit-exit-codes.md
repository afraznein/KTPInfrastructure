### `scripts`: one exit-code standard for the audit and check scripts (2026-11-30)

The audit family used four conventions. `audit-fleet-drift.py` and
`ktp-timezone-drift.py` exited 2 for drift and 1 for their own failure;
`audit-config-key-drift.py` did the reverse; `audit-distribute-drift.py` and
`ktp-restart-drift.py` exited 1 for drift and for an unreachable host alike.
`fleet-audit-gate.sh` told "did not run" from "drift" by matching output text.

The standard, in `scripts/README.md` ("Exit codes") and `scripts/ktp_exit_codes.py`:
**0 clean, 1 finding, 2 could not look.** 2 outranks 1, a check that could not
look never exits 0, and a caller treats any status it does not know as
could-not-look. It was already the majority convention.

- `audit-fleet-drift.py`: 1 is drift, 2 is could-not-look (was 2 and 1). A host
  whose snapshot failed now makes the run exit 2 instead of leaving the status
  to the hosts that answered, the run prints `hosts reached: n/m`, and that
  host's standing drift items stay in the state file instead of reading as
  resolved.
- `ktp-timezone-drift.py`: 1 is drift, 2 is a check that cannot be trusted (was
  2 and 1).
- `audit-distribute-drift.py`, `ktp-restart-drift.py`: an unreachable target or
  host is 2, not 1. Drift on the hosts that were reached still prints.
- All five Python checks end in `ktp_exit_codes.run(main)`: an uncaught
  exception or a `sys.exit("message")` exits 2. Python's default for both is 1,
  the finding code.
- `ktp-verify-post-swap.sh`: exits 2 when it finds no instance to check. Run as
  root it used to print `fully activated` and exit 0.
- `ktp-monitor-patch-check.sh`: no instance found is 2, not the 1 it shares with
  a broken monitor patch.
- `ktp-install-freshness.sh`: could-not-run is 2 (was 1), including an
  unguarded command failure, through an `ERR` trap. Any report-child status
  other than 0 and 1 writes no result, and so does a traceback under exit 1,
  which was being read as stale rows.
- `audit-config-key-drift.py`: exit 3 when the only shortfall is paths every
  target excludes by name. It was a 2, the same code as a required path that
  was never compared.
- Callers, changed in the same commit. `fleet-audit.yml` writes each check's
  status to `<name>.rc`; `fleet-audit-gate.sh` decides on it and keeps the
  completion line as a cross-check that fires when the two disagree. It is
  quiet on the config-key check's 3 and fires on every 2.
  `ktp-fleet-audit.sh` reads 1 as drift and refuses a verdict whose output does
  not show every host reached.
- A partial restart-drift or distribute-drift sweep is now news on every run,
  as a partial config-key sweep already was. It used to fire once, as a change.

Tests: `tests/unit/test_exit_code_standard.py` (each script's three exit paths,
the wrapper with its child faked), plus new cases in `test_fleet_audit_gate.py`,
`test_fleet_audit_collect_step.py` and `test_install_freshness_fetch_only.py`.

**Deploy:** `ktp-install-freshness.sh` and `ktp-verify-post-swap.sh` are
installed copies and need reinstalling. `ktp-fleet-audit.sh` must be installed
together with a checkout that carries the new `audit-fleet-drift.py`; a mixed
pair refuses rather than passes. The PR body has the ordered checklist.
