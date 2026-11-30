### `demos`: the weekly deletion notice now states the retention policy (2026-11-30)

The Sunday "HLTV Demos — Scheduled for Deletion" post gains one standing line before the archive link:
`Retention: official KTP match demos are kept permanently · drafts 180 days · 12-man and scrim 30 days`.

- `ktp-demo-retention.sh` builds it from the `RETENTION` table, so changing a day count changes the notice. Tiers sharing a value are grouped.
- New `PERMANENT_TIERS` and `TIER_LABEL` tables feed the line only; what delete sweeps is unchanged.
- No new posts: the line appears only when the preview already posts.
