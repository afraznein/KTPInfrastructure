### data-server health: a private list of tables that are locked on purpose (2026-12-29)

- `ktp-data-server-health.sh` also reads expected-ungranted table names from `/etc/ktp/grants-expected.conf`
  (exact names, one per line, `#` for a reason). It is for a table whose name should not be in this public repo.
- A missing, empty or malformed file filters nothing, so a new table without a grant still alerts.
- Takes effect once the script is installed on the data server and the file is written there.
