### `report_service aggregate` skips a tick whose inputs have not changed (2026-12-11)

`aggregate` read the latest publishable report body for every in-season match on every 15-minute
tick: about 700 rows of 1.5 to 2.2 MB each, so roughly 1.2 GB per run through a 1 GB InnoDB buffer
pool. It was 42% of the data server's slow-log entries and the main reason the pool ran cold.

- **First query reads ids, not bodies.** It is the same latest-per-match join and the same scope
  rule (`--since` plus official match type), selecting `r.id` instead of `r.report`.
- **A marker of the inputs** is kept in `$STATE_DIRECTORY/aggregate.marker`: a sha256 over the
  in-scope ids in pooling order, the `--since` floor, and the bytes of every `scripts/*.py`. If it
  matches the last successful run, the step prints `inputs unchanged ... nothing to do` and exits 0.
  Report rows are append-only, so a new or regenerated report is a new id and forces a run, as do a
  match leaving scope, a different floor and any code deploy.
- **Otherwise** the bodies are fetched by id in chunks and pooled in the same order as before, so
  the payloads, and therefore the payload sha and revision logic, are unchanged.
- The marker is written only after every insert succeeded. A missing, unreadable or unwritable
  marker, or no state directory at all, means a full run (the old behaviour). `--force` runs in full.
- **`systemd/ktp-reports.service`** gains `StateDirectory=ktp-reports` (`/var/lib/ktp-reports`,
  owned by the unit's user). Without the unit change the new code runs in full every tick.
- **`tests/unit/test_report_aggregate_marker.py`**: skip on unchanged inputs, full run on each
  input that can change the payload, payloads equal to the single-query path (fixture is
  order-sensitive), no marker after a failed insert, and the unit's `StateDirectory=`.

⚠️ **Nothing changes on the box until the serving checkout is brought to `main` and the unit is
reinstalled** (`docs/runbooks/REPORT_PIPELINE_INSTALL.md` § 4).
