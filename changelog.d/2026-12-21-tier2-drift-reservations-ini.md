### Tier 2 drift check: `reservations.ini` must stay off the runner (2026-12-21)

- `ktp-tier2-stack-drift.py` no longer reports `configs/reservations.ini` as missing from the
  runner. It holds live feed and handoff secrets, written straight to each game server, so the
  runner lacking it is correct. The exemption is that one name; other configs are still compared.
- The check now reports the opposite case: `reservations.ini` present on the runner for over an
  hour. It reads the path and mtime only, never the contents. The hour covers a Tier 2 run, whose
  reservations test writes a fake copy and removes it.
- `sync-runner-stack.py` takes its config list from the same allowlist, so it can no longer copy
  the file. Before this, `--add-missing-configs` would have.

No migration. Deploy: data server, `ktp-install` of `ktp-tier2-stack-drift.py`.
