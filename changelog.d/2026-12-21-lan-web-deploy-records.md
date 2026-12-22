### deploy-lan-web.sh: record the deploy in the manifest (2026-12-21)

- After its last drift check, a lan-web deploy writes a `ktp-install --record-only` row for each
  shipped file whose last row does not already match, and a `--record-removed` row for each recorded
  file it deleted. Before this, every lan-web deploy left `ktp-install --report` calling the changed
  files DRIFT. `scripts/ktp-lan-web-record.py` works out the rows; `ktp-install` on the box checks
  each file before writing.
- A recording failure, or a `ktp-install` on the box too old for it, prints a warning. It never fails
  a deploy. `--force-unreviewed-source` records nothing and says so.
- The first deploy after this records all shipped files (about 220), one `ktp-install` run each.

No migration. Deploy: none for the script itself (it runs from a checkout). The data server needs the
`ktp-install` that has `--record-removed` first.
