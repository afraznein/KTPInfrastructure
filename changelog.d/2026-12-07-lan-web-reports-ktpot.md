### lan-web: nightly match reports cover `.ktpOT` overtime matches too (2026-12-07)

- `tools/build_lan_reports.py`: the official allowlist is now `.ktp` (0) and `.ktpOT` (4), the same set as
  the league's `scripts/report_scope.py`. A `.ktpOT` match gets a public report and joins `/stats`; a
  scrim, 12-man, draft, draft overtime or untyped match is still held until `--include` names it.
- `docs/runbooks/LAN_MATCH_REPORTS.md` says the same.
