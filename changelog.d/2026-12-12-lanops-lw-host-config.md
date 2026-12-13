### `lan-web` host pieces: health check, no uvicorn access log, text compression (2026-12-12)

`ktp-data-server-health.sh` now asks lan-web's local `/health` on every hourly run and pages
`lan-web-health=failing` unless it answers 200 with `"db":"ok"`. A hung worker or a lost
database leaves the unit `active`, so the unit state was never going to show either. The leg
is gated on `/etc/systemd/system/lan-web.service`.

`sites/lan-web/deploy/lan-web.service` runs uvicorn with `--no-access-log`. nginx already
logs every request; uvicorn's copy kept invite links and Steam sign-in returns in the journal,
which is capped by size rather than age.

New `ops/data-server/nginx/conf.d/ktp-gzip-text.conf` compresses CSS and JavaScript for
every site on the data server. Only those types are listed, so FastDL's game files are
untouched. The lan-web README says how to run `migrate.py` as the service with
`systemd-run`, and lists the host pieces `ktp-install` places. Nothing here is installed
until the operator runs it.
