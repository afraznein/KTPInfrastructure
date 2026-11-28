### docs: DEVELOPMENT_HISTORY, TECHNICAL_GUIDE and README brought current (2026-11-28)

Both narrative docs had stopped in mid-August: the history ended at the engine `.931` release and
the guide's mechanisms were last checked against source on 2026-07-20.

- `docs/DEVELOPMENT_HISTORY.md` gains four sections covering 2026-08-16 to 2026-11-28 (late
  August, September, October, November), dated, with what changed and why, across the engine,
  KTPAMXX and its modules, the plugins, the stats daemon, the services and this repository's own
  tooling. Private components are described by purpose only.
- `docs/TECHNICAL_GUIDE.md` was re-read section by section against `origin/main` of each owning
  repository. Wrong signatures, cvars, config keys and flows were corrected, several snippets that
  did not match source were replaced with the real code, and the mechanisms added since July were
  written up. The remaining per-component version pins are gone, including the version columns in
  the repository tables; the guide points at the fleet version table instead. Its header says what
  was and was not re-verified.
- `README.md`: the deploy section now leads with wave staging, the repository tree lists the
  directories added since August, the related-projects links point at GitHub instead of sibling
  directories, and the scheduled-task table points at `ops/cron-inventory/` as the reference.
