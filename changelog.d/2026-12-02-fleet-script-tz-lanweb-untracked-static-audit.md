### `scripts`, `provision`, CI: zone-aware restart timestamps, the lan-web untracked-file gate, static pages in the weekly audit (2026-12-02)

- `hltv-restart-all.sh` and `ktp-scheduled-restart.sh.example` label their
  `America/New_York` timestamps with `%Z`, so summer reads EDT. Both
  hard-coded `EST`, an hour off from the label from March to November.
- `provision/deploy-lan-web.sh --apply` refuses when `sites/lan-web/app/`
  holds files that are not tracked (gitignored ones such as `.env` included)
  and that `lan-web-sync.exclude` does not cover. The reviewed-tree gate used
  `git diff`, which cannot see untracked files, while rsync ships them.
  `--force-unreviewed-source` still overrides.
- `ktp-systemd-alert.py`: the docstring gave the health check a 10-minute
  cadence; it is hourly.
- `fleet-audit.yml` runs `audit-static-pages.py` in the collect job, uploads
  `static-pages.txt` and `static-pages.rc`, and names the file in the triage
  prompt. `fleet-audit-gate.sh` leg 13 raises a drifted page on every run (a
  level, retired by copying the page to the box); a page it could not fetch is
  leg 12's could-not-look.
