# support-poller

Polls all 24 fleet instances over A2S and pushes a public status document to
`ktpleague.gg`. This is the surviving remnant of the `support.ktpdod.com` web app,
adopted here when that vhost was decommissioned (2026-09-02/03).

## Why only these files

The old app was 26 files. It was never fielded, `support-web.service` is stopped, its
nginx vhost is out of `sites-enabled`, and its source was removed from this repo on
2026-12-02 (last present at `aaff71d112`). What still runs is the poller timer, whose
import closure is exactly:

    tools/run_poller.py -> app.poller -> app.a2s, app.hostname

`app/__init__.py` is empty but required — `run_poller.py` does `from app import poller`,
and `poller.py` uses relative imports.

## Layout mirrors production deliberately

Paths here match `/opt/support-web` one-for-one, so `md5sum` compares directly between
this tree and the box. Flattening the package would break both the relative imports and
that comparison.

## Deploy

The units in `deploy/` have not been installed on the box yet: the live
`/etc/systemd/system/support-poller.{service,timer}` are older copies, and
installing these is a separate step from deploying the Python files. The live
service still has `EnvironmentFile=-` (missing file ignored); the repo copy drops
the `-` so a lost env file fails the unit.

The old app's other modules are still in `/opt/support-web/app` as dead code; the
poller never imports them, and `docs/LIVE_SCRIPT_INVENTORY.md` lists them as
`RETIRED`.

Not automated. The unit runs `/opt/support-web/venv/bin/python tools/run_poller.py` as
`supportweb`, on a timer, reading `/etc/ktp/support-web.env` (which holds the push
secret — never commit it).

The unit fails to start if that env file is missing, and the poller exits 8 when the push
secret or URL is unset, so a lost secret shows up as a failed unit instead of a quiet one.

After each successful push the poller writes `/var/lib/support-web/last-push`;
`scripts/ktp-data-server-health.sh` alerts when it is older than 15 minutes. Miss streaks
carry between runs through `detail.json`, so a server reads down after three missed polls.

## Tests

    python -m pytest services/support-poller/tests

Run by `config-tests.yml` in its own pytest process, because the package is named `app`.
