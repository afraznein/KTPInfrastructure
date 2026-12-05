### wave tools: failures that read clean, and an interrupt that staged anyway (2026-12-04)

- `ktp-wave-ledger.py reconcile` fails when a wave past its activation time has
  not activated on every target. A wave that activated nowhere left the fleet
  uniformly on the old build, which matches its row, so the run printed clean
  and exited 0.
- `stage-wave.py`: Ctrl-C during a stage now stops each host after the instance
  in progress and runs the same unwind a failed stage runs. Before, the pool
  finished every push and the exception skipped the unwind, the manifest and the
  ledger, leaving an unrecorded wave to swap at 03:00.
- `stage-wave.py --unstage` refuses a soak-verified wave, removes only the
  wave's own targets, and checks that the wave has not activated before removing
  anything, so the same md5 staged by a later wave is no longer deleted on the
  way to a refusal.
- The hand-record line printed when the ledger write fails carries
  `--instances` for a narrowed stage.
- The ledger sweep reads `*.new.partial` and reports a leftover as
  `PARTIAL_LEFTOVER` (information, never a failure).
- `deploy-restart-script.py` refuses a live run between 02:50 and 03:15 ET
  (`--allow-swap-window` overrides) and is runnable through
  `run-fleet-script.py`.
- `sync-runner-stack.py`'s freshness check covers `amxx_version.py`, which the
  drift module it loads reads.
