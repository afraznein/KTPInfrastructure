### lan-web: the deploy fails on an unhealthy service, the MySQL tests refuse a real database, two report tools check what they claim (2026-12-04)

- `provision/deploy-lan-web.sh` no longer ends "in sync" on a service that answers 500 or 503.
  Its last step pipes `/health` into the new `scripts/ktp-lan-web-health.py`, which passes only a
  200 with `"status": "ok"` whose `migration` is the newest file in the checkout, and the deploy
  exits 4 otherwise. With `--allow-pending-migrations` a schema behind the checkout is a warning.
- `sites/lan-web/tests_mysql/` refuses to run unless `LAN_DB_NAME` ends in `_test` and
  `LAN_WEB_ENV` is not `prod`; every test there deletes the roster tables. The CI database is now
  `ktp_lan_test`.
- `tools/build_lan_reports.py withdraw` refuses a day with no batch instead of printing
  "withdrew". `tools/load_match_scoreboard.py` refuses a file for any edition but the running
  one unless `--edition` names it again, because that column alone decides who sees the
  scoreboards.
