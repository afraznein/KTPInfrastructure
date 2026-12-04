### `deploy-lan-web.sh` ships `tools/`, `migrations/` and `migrate.py`, and the drift check covers them (2026-12-03)

The lan-web deploy synced `app/` only. The reset tool, the report batch, `migrate.py` and the
migration files on the box were neither shipped nor compared, so a tool fixed on `main` could be
the unfixed one in `/opt/lan-web/tools` with nothing to say so.

- `provision/deploy-lan-web.sh` now syncs `app/`, `tools/` and `migrations/` (each into its own
  directory on the box, with `--delete` and the one exclude list) and copies `migrate.py`.
  `--delete` is per directory, so `data/`, `venv/` and the env file beside them are out of reach.
  The reviewed-tree and untracked-file gates and the backup tarball cover the same paths.
- `scripts/ktp-lan-web-drift.py` compares the same four paths (`TARGETS`), with the same exclude
  list and the same refusal: a file that exists only on the box, in any synced directory, is exit
  3 and stops the deploy. A directory the box has never had is reported and read as "never
  deployed"; one that cannot be read is a failed check, not an empty one. A test holds the
  script's list and the deploy's list equal.
- The pending-migration refusal is kept. Because shipping a file is not applying it,
  `--migrations-only` ships `migrations/` and `migrate.py` without a restart, so the order is:
  ship migrations, run `migrate.py` on the box, deploy.
- `LAN_WEB_SRC` / `LAN_WEB_REMOTE` named the app directory alone and are refused if set; use
  `LAN_WEB_SRC_HOME` / `LAN_WEB_REMOTE_HOME`.

Nothing was deployed. The first dry run after this merges will list what is on the box under
`tools/` and `migrations/` for the first time; expect drift, and read any box-only line before
forcing past it.
