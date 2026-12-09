### sites: the 2027 edition's key is `philly-2027` (2026-12-09)

- The internal key moves from `denver-2027` to `philly-2027` in lan-web, its templates and tests,
  `build_site.py`, `design/prototype.html` and `sponsors/philly-2027.json`, so no URL, page source or
  API call names Denver.
- Old links keep working: a GET or HEAD whose `?edition=` names `denver-2027` gets a 301 to the same
  URL with `philly-2027` (`app/legacy_editions.py`), and `config.canonical_edition` maps the old key
  in `asked_edition`, the stats page, the award endpoints and `LAN_EDITION` itself.
- `migrations/0041_philly_2027_edition_key.sql` moves every edition-scoped row, the `lan_editions`
  record and the `terms:`, `stats_published:` and `awards_published:` settings in one transaction,
  and refuses if `philly-2027` already holds different data. `tools/check_0041_philly_2027_key.sql`
  counts both keys per table.
- Migration 0029 and the earlier changelog entries keep the old key: they record what ran.
