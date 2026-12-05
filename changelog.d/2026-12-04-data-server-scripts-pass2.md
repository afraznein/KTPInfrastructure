### data-server scripts: delete guards, one health deadline, restart re-posts, redaction shapes (2026-12-04)

- The three deleting jobs (`ktp-credential-carrier-purge.sh`,
  `ktp-demo-cleanup-auto.sh`, `ktp-ac-retention.sh`) accept only `DRY_RUN=0` or
  `DRY_RUN=1` and refuse anything else before doing any work.
- `ktp-credential-carrier-purge.sh` prints `SWEEP_COMPLETE` only when `find`
  finished cleanly, exits 1 otherwise, and touches
  `/var/lib/ktp-credential-carrier-purge/last-success` on a complete run;
  `ktp-data-server-health` watches that stamp (eight-day ceiling).
- `ktp-data-server-health.sh` runs every bounded call against one deadline inside
  cron's 600 s, and its MySQL legs carry a server-side `max_execution_time`.
- `ktp-hitreg-score.sh` takes a server-side `GET_LOCK` and scores nothing without
  it, so a statement left running by a killed client is not stacked on.
- `hltv-restart-all.sh` records `undelivered` when a post fails, so the next run
  posts even when it is green.
- `ktp-demo-publish.sh` still rebuilds the pages when the organizer fails, then
  exits 1.
- `hltv-demo-renamer.py` splits its log read on `\n` only.
- `hltv-api.py.example` defangs `key=` in the logged request line.
- `ktp-deploy.py` names the actor from the account, not from `LOGNAME`/`USER`.
- `audit_redact.py` also redacts GoldSrc `cvar "value"` lines, `MYSQL_PWD=`,
  attached `curl -uuser:pass`, `IDENTIFIED BY '...'` and `lftp -u user,pass`.
- `systemd/ktp-wave-sweep.{service,timer}` are marked retired.
