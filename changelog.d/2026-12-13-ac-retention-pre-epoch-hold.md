### `ktp-ac-retention`: weapon sweeps skip when nothing is old enough (2026-12-13)

`scripts/ktp-ac-retention.sh` now reads `MIN(ingested_at)` before each weapon sweep and runs
the `DELETE` only when some row is older than `WEAPON_RETENTION_DAYS`. The ruled 36500-day
hold puts the cutoff in 1927, which a TIMESTAMP column cannot hold, so MySQL dropped
`idx_ingested` and scanned the whole table: `type=ALL`, ~10.2 M rows, about 25 s a night on
`ktp_ac_weapon_switches` for 0 rows deleted. The `MIN()` read is "Select tables optimized
away". The DRY_RUN counts take the same gate. A row that is old enough is still deleted in the
same batches, so the hold is unchanged.
