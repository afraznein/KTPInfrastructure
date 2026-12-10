# LAN per-match stats: two stores, and how to retire one

lan-web holds per-match player stats in two places, built by two scripts that read different
sources. This page says which is which, where they disagree, and the order to retire the older
one without breaking the 2026 record. Step 1 is built (the loader guard); the rest is still a plan.

## The two stores

| | 2026 scoreboard | 2027 match reports |
|---|---|---|
| Tables | `lan_matches`, `lan_match_scoreboard` (`migrations/0018_match_scoreboard.sql`) | `lan_report_batches`, `lan_match_reports` (`migrations/0022_match_reports.sql`) |
| Built by | the static site's stats build, then `tools/load_match_scoreboard.py` loads its JSON | `tools/build_lan_reports.py` through `app/report_build.py`, nightly per day |
| Served at | `GET /api/stats/match/{key}` (`app/routes/api_routes.py`), read by the static `/match/<slug>/` shells (`sites/wsdod-lan-2026/design/prototype.html`, the scoreboard fetch) | `/reports/` and `/reports/{key}/` (`app/routes/report_routes.py`) |
| Gate | `seeding.stats_public(edition)`; staff always | `match_reports.access`: the running edition waits for `stats_published` and a released batch |
| Shape | one row per player per half; kills, deaths, headshots, damage, flags, assists, best streak | one JSON payload per match (contract-versioned): teams, players, halves, weapons, hit groups, duels, captures, cap breaks |
| Assists from | `hud_player_stats` (the HUD counter; `app/match_stats.py` `SOURCES`) | `hlstats_Events_PlayerPlayerActions`, action `assist` (`app/report_build.py`, `QUERIES["assists"]`) |

The assist sources are the real disagreement. The HUD counter also counts warmup, and nothing
fills the HUD tables while an event is played offline, so the two stores can give one match two
assist totals. The 2026-11-28 proof run found exactly that on one match.

## Why both exist

The scoreboard came first, for the 2026 weekend, whose match pages are static shells baked by
`build_site.py` from `lan-stats/match-slugs.json`. The reports came with the 2027 work and read
the match record directly. Nothing makes 2027 use the scoreboard: there are no 2027 match
shells and no 2027 scoreboard file. The risk is drift by habit: someone loads a 2027
scoreboard because the loader is there, and the site then carries two different numbers for
one match.

## The plan

1. **Freeze the scoreboard at 2026.** The 2026 scoreboard is the published record of that
   weekend and stays as it is. Make the loader refuse any edition that has a match-report batch
   (`lan_report_batches`), so a 2027 scoreboard cannot be loaded beside its reports. This is a
   small code change in `tools/load_match_scoreboard.py` with a test. It needs one read of the
   live table first: if a 2026 report batch exists (the proof run may have written one),
   the guard must key on something other than "has a batch", or it blocks reloading the
   2026 record.
2. **Point new match pages at the reports.** If 2027 ever gets per-match pages on the static
   site, they link to `/reports/{key}/` instead of fetching `/api/stats/match/{key}`. Nothing
   to change today, because no 2027 shells exist.
3. **Say which assists a page shows.** The 2026 shells already print the source of every figure
   (`match_stats.SOURCES`). The report page should do the same for assists, so a reader comparing
   the two sees why they differ instead of assuming one is wrong.
4. **Retire the endpoint only when the 2026 shells move.** `GET /api/stats/match/{key}` and
   both 0018 tables stay as long as the 2026 `/match/<slug>/` pages fetch from them. Moving
   those pages to a report-shaped payload would mean building 2026 reports from the 2026
   match record, which would change 2026's published assist figures. That is an operator call,
   not a cleanup, so it is not part of this plan.

## Checks before step 1

- `SELECT edition, COUNT(*) FROM lan_report_batches GROUP BY edition;`
- `SELECT edition, COUNT(*) FROM lan_matches GROUP BY edition;`

If the first returns no 2026 row, the guard can be "refuse an edition with a batch". If it
returns one, key the guard on the edition record instead (for example, refuse any edition
after the last one with a scoreboard).

Read on 2026-12-10 (production `ktp_lan`, read-only): `lan_report_batches` and
`lan_match_reports` were both empty, and `lan_matches` held 56 matches, all `philly-2026`
(1,344 scoreboard rows, none orphaned). No 2026 batch exists, so the guard refuses an edition
with a batch. Because the batch table is empty until an event's first nightly run, it also
refuses an edition with no scoreboard yet; otherwise a 2027 file loaded before that first
batch would pass.
