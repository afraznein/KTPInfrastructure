### mmr: the data server imports the weekly MMR payloads itself (2026-12-08)

- New `scripts/mmr_import_published.py` fetches `mmr_openskill_payload.json` and
  `rating_methodology_payload.json` from the public `mmr-ratings` branch and runs
  `report_service import-mmr` on each. An unchanged payload writes nothing.
- New `systemd/ktp-mmr-import.{service,timer}`: daily at 15:27 UTC as `ktpreports`
  from the serving checkout, `OnFailure=` alert, log `/var/log/ktp-mmr-import.log`.
  `ktp-reports`' sync step publishes the new revision to the site.
- CI still holds no write credential; the import moved from a manual step to a timer.
- Ships uninstalled: install steps in `docs/runbooks/REPORT_PIPELINE_INSTALL.md`.
