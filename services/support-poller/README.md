# support-poller

Polls all 24 fleet instances over A2S and pushes a public status document to
`ktpleague.gg`. This is the surviving remnant of the `support.ktpdod.com` web app,
adopted here when that vhost was decommissioned (2026-09-02/03).

## Why only these files

The old app was 26 files. `support-web.service` is stopped and its nginx vhost is out
of `sites-enabled`, so the web half is gone. What still runs is the poller timer, whose
import closure is exactly:

    tools/run_poller.py -> app.poller -> app.a2s, app.hostname

`app/__init__.py` is empty but required — `run_poller.py` does `from app import poller`,
and `poller.py` uses relative imports.

## Layout mirrors production deliberately

Paths here match `/opt/support-web` one-for-one, so `md5sum` compares directly between
this tree and the box. Flattening the package would break both the relative imports and
that comparison.

## Deploy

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
