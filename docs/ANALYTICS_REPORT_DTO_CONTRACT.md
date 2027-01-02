# Analytics report DTO contract

`scripts/analytics_report_dto.py::sanitize_report` turns one internal match
report (`scripts/match_analytics.py::build_report`) into the payload stored in
the website's `ktp.match_report.payload`. This file describes the blocks whose
meaning is not obvious from their names.

## Versions

| `contract_version` | report `schema_version` | Change |
|---|---|---|
| `analytics-report-dto-v1.0.0` | 7-9 | Box score, trades, multikills, recap speed, ratings, lane analytics, spatial layers |
| `analytics-report-dto-v1.1.0` | 10 | Adds `in_game_result`, `player_halves`, `lane_analytics.depth_profiles.units`; always carries `ratings.ktpr_v2.display_scale` |
| `analytics-report-dto-v1.2.0` | 11 | Adds `kill_streaks`, `weapon_sides`, `duels_by_side`, `player_classes`, `players[].best_streak`, `player_halves.rows[].side` and `.best_streak`; cap breaks in `player_halves` take the producer half |
| `analytics-report-dto-v1.3.0` | 12 | Adds `score`, `points_per_minute`, `grenade_kills`, `grenade_damage`, `grenade_damage_taken` to `teams[]`, `players[]` and `player_halves.rows[]`; `map_profiles` (season aggregate) adds `kills_per_minute` and `points_per_minute` |
| `analytics-report-dto-v1.4.0` | 16 | Adds top-level `key_moments`: the match's highlight windows ranked on flag swing, names only |
| `analytics-report-dto-v1.5.0` | 17 | Adds top-level `progression` (cumulative per-player series per half: kills, deaths, damage; per-team flag differential) and `box_score_scale` (fill-bar denominators and match-best names per `players[]` field) |
| `analytics-report-dto-v1.6.0` | 18 | Adds top-level `plays` (each player's best plays and the match's top three; the worst play — the dunce — is computed but stays private), valued on `flag_swing_v1` with excursions from positions. `flag_swing` cap credit now joins per-credit rows within ±3 s of wall clock; caps had been uncredited in every production report before this |
| `analytics-report-dto-v1.7.0` | 19 | `map_control` and `progression`'s `teams[]` (flag differential) are now translated to report-team convention — both were silently backwards in half 1 of every two-half match, since DoD swaps Allies/Axis at halftime and these blocks carried raw engine side. Adds top-level `capouts` (completed cap-outs: one side owning every flag, `{half, game_time, team}`) |
| `analytics-report-dto-v1.8.0` | 20 | `progression` gains `cap_breaks` and `cap_participation` player metrics. Neither needed new capture: `hlstats_Events_PlayerActions` has carried a producer clock for cap breaks since `migrate_021_capture_observability.sql` (KTPHLStatsX), this pipeline had just never probed for it; `cap_participation` reuses `credit_timeline` (the per-credit rows `capture_credit_timeline_fact.sql` already computes for `flag_swing`'s cap-credit join, v1.6.0) — no second query |
| `analytics-report-dto-v1.10.0` | 23 | `assists`, `cap_breaks`, `capture_credits` and `kda_ratio` are `null`, not `0`, where the match predates the producer (see below). No key is added or removed |
| `analytics-report-dto-v1.11.0` | 25 | Per-hit damage is decided per match: a match that ended before `ktp_damage_events` began publishes Statsme `damage_dealt` and `null` for the columns only the per-hit ledger supplies (see below). A `teams[]` damage total with any unknown member is `null`. No key is added or removed |


| `analytics-report-dto-v1.12.0` | 25 | Adds top-level `glossary`: a reader-facing `what` and a declared `unit` for every published box-score, `flag_swing` and `accumulation` field, plus the metric contract it was transcribed from. The ratings block already carried its own `definition` and `display_scale`; everything else was published with no definition a reader could reach, which produced two misreadings of a 100-centred index (a KAST of 125 read as a percentage; and earlier, keep-the-prac #679/#691, a second z-transform applied to an already-scaled value). The multikill window in the `fast_*k` definitions is read off `shadow_timelines.config` per report rather than restated, so it cannot drift from the config the numbers were built with |
| `analytics-report-dto-v1.13.0` | 30 | Adds top-level `connection` (see below): per player, the share of 10 s windows in which they were the server's worst client for jitter / latency / drops, their own ping sampled at each shot where the shot-detail stream was on, and the engine session that ended in this match; per match, drops per window and lag-compensation state. Match page only by ruling (2026-10-11): not a general stat, not a rating input. No other key changes |
| `analytics-report-dto-v1.14.0` | 30 | `connection.players[]` removed before any renderer consumed it: per-player connection numbers are own-row-only by ruling (2026-10-11, revising the same day's "match page only") and are served by the private player tier, never the public report. `connection` keeps the server-level `match` figures and `instruments`, and gains a `privacy` sentence. No other key changes |
| `analytics-report-dto-v1.15.0` | 34 | `connection.instruments` gains `client_slice` and `settings`. The producer's private `connection.players[]` gains `halves[]` (see below): per half, the engine's per-client slice -- own frame time `msec.{p50,p95,max}`, move-packet gap `arr_ms.{p50,p95,max}`, `pps`, `cmds_pkt`, `fps_est`, `drops`, `interp_floor`, `interp_cap`, `stale_delta` -- and the `settings` the client declared for it (`cl_updaterate`, `cl_cmdrate`, `rate`, `ex_interp`, `fps_max`, `cl_lc`, `cl_lw`). Public block unchanged apart from the two flags; own-row-only stands |
| `analytics-report-dto-v1.16.0` | 35 | Private tier: each `connection.players[].halves[]` entry is now the sum of that half's 60 s slices (KTPCvarChecker 7.44) and gains `minutes[]` -- per slice `ts`, `span_s`, `pps`, `cmds_pkt`, `msec.{p50,p95,max}`, `arr_ms.{p95,max}`, `drops`, `stale_delta`; `null` when the half arrived as one row. Half `msec`/`arr_ms` p50/p95 become the weighted median of the minutes' percentiles; `max` and every count stay exact. Public block unchanged |
| `analytics-report-dto-v1.17.0` | 36 | `halves[].minutes` renamed `halves[].slices`: KTPCvarChecker 7.45 flushes every 10 s, not 60, so each row is one 10 s slice aligned to the server's `net:` windows. Same fields per row. Renamed before any consumer read it -- v1.16.0 was merged but never served (the precedent is v1.14.0) |
| `analytics-report-dto-v1.18.0` | 37 | Private tier: each `connection.players[]` row gains `league_alias` (the player's league alias, from SteamID through the website's `player_steam` -> `player`, status `current`) and `league_registered` (`true` / `false`, or `null` when the registry could not be read or the player has no SteamID). `connection.instruments.league` says which. Name players by `league_alias` where it is set, with `player_name_at_match` beside it; where `league_registered` is `false`, keep the in-game name and mark the player as not a league player (ruled 2026-10-25). The public block is unchanged: it carries no player rows |
| `analytics-report-dto-v1.19.0` | 41 | Adds top-level `outnumbered_kills` (`outnumbered_kill_v1`) and `fight_clutches` (`fight_clutch_v1`), and `players[].outnumbered_kills` / `players[].fight_clutches` with glossary entries: the two clutch definitions ruled 2026-10-05, shown separately and never summed (see below). `fight_clutch_v1` stops censoring a whole half because one roster member was absent from it; an envelope from before schema 41 reads `unavailable` rather than publish that undercount |
| `analytics-report-dto-v1.20.0` | 42 | `players[].deaths` becomes the scoreboard's deaths column (frag + teamkill + suicide victims, as DoD counts them and as the fixture box score on the site already did); enemy-only moves to the new `players[].enemy_deaths`, with a glossary entry. Kills and deaths also count a frag inside the cap-out freeze (`match_id` NULL, `producer_match_id` set) that the scoreboard credited. A reader that summed the map pages of the S10 finals read 150 deaths where the fixture page read 158 |
| `analytics-report-dto-v1.21.0` | 43 | Adds `players[].observed_seconds`: seconds the player was observed (each half's first-to-last position sample, summed), `null` when never sampled, with a glossary entry. Not in `box_score_scale`: it is a denominator, not a performance. `ratings.ktpr_v2` moves to `definition_version` 2 -- its `multikill` and `swing` components are per observed minute (see below), and `parameters` gains `minimum_observed_seconds` and `count_components_per` |
| `analytics-report-dto-v1.22.0` | 47 | Adds `ratings.ktpr_v2.players[].kost_f_pct` with a `display_scale.kost_f_pct` entry: KOST-F, the KAST-F share without credit for surviving a flag fight the player took no part in (see below). `null` when the per-hit damage feed or the cap-break feed is missing for the match. Not part of the rating. |
| `analytics-report-dto-v1.23.0` | 48 | Adds top-level `kill_detail`: per player, how far away their kills were (median and a count per distance band) and where the killing hit landed (a count per body group). Counts only; no kill position, time or victim. A report built before schema 48 reads `status: unavailable`, flag `not-in-report`. Not part of any rating. |
| `analytics-report-dto-v1.24.0` | 49 | Adds `spatial.grenade_detonations`: where every grenade went off, as `cells` on the fine grid (`detonations`, `team1`, `team2`, `frag`, `stick`) and as unattributed `points` (`half`, `game_time`, `grenade` frag/stick/other, `team` = thrower's engine side 1 Allies / 2 Axis, `x`, `y`). Read from the `removed` row of `ktp_grenade_entity_events`, which is the detonation (542 of 601 on the specimen sit at the 5.0 s fuse). The season aggregate's `season_spatial.maps[].grenade_detonations` pools the cells per map. |
Minor versions only add keys. A consumer that matches the
`analytics-report-dto-v1.` prefix keeps working; one that needs the new blocks
checks for them, because a v1.0.0 row never has them. A breaking change is a
new major version.

`ratings.ktpr_v2.display_scale` is the exception to that rule: it was added
while the contract still read v1.0.0, so a v1.0.0 row may or may not carry it.
Every v1.1.0 row does.

The report `schema_version` changes whenever `build_report` output changes, and
`report_service generate` regenerates every in-season match that has no report
at the current schema. `report_sync` then inserts those as new rows.

## Who reads these rows

This section is here because the rest of the file describes what the producer
writes and says nothing about what a consumer does with it — and the four
exception classes below are only safe to the extent that each consumer handles
them. It is written off `searse/keep-the-prac` at `main` `1972d07c`
(2026-11-04); the files and symbols are the stable part, line numbers are not.

The served table is **`ktp.match_report`**, not `public.match_report`.
`report_sync.supabase()` sends `Accept-Profile: ktp` and `Content-Profile: ktp`
on every request, so a reader or a hand-run query that omits the schema either
errors or reads whatever is in `public`.

Rows are **append-only and never updated or deleted**. `report_sync` asks the
site which `(match_id, report_schema_version, revision)` triples exist and
POSTs only the missing ones, so a regenerate adds a row beside the old one
rather than replacing it. Every consumer therefore has to pick a row, and
picking is where they differ.

**`match_report.contract_version` is not the payload's vintage.** It is the
module constant `analytics_report_dto.CONTRACT_VERSION`, stamped by
`sanitize_report` at sync time and never read from the stored report. The
payload's vintage is `report_schema_version`, which the DTO copies from the
stored report into `source.report_schema_version`. So a row can read the
current contract and carry a years-old schema: the contract column records
which sync-time code wrote the row. Any question about what a payload
*contains* keys on the schema version; the contract version only says which
minor's guarantees the writer was promising. The prefix every reader filters on
is the major, so this does not break them — it does mean a check written
against the contract string will clear a row whose payload predates the thing
being checked for.

| Surface | Reader | Query | Picks | Prefix filter |
|---|---|---|---|---|
| `/stats/matches` (list) | `getMatchReportSummaries`, `features/public-match-report/data.ts` | `order(id desc).limit(limit * 4)`, default `limit` 200 | first row seen per `match_id`, i.e. the highest `id` | before the pick |
| `/stats/matches/<id>` (one match) | `getMatchReport`, same file | `eq(match_id).order(id desc).limit(1)` | the highest `id`, unconditionally | **after** the pick |
| Season stats | `latestReports`, `features/stats/report-aggregate.ts`, fed by `features/stats/report-data.ts` | `in("match_id", …)` — no order, no limit | highest `id` per `match_id` | before the pick |
| Player page | `latestReports`, `features/players/modern-depth.ts`, fed by `modern-depth-data.ts` | `in("match_id", …)` — no order, no limit | highest `id` per `match_id` | before the pick |
| Weapons page | `latestReports`, `features/weapons/faction/attribute.ts`, fed by `faction/data.ts` | `in("match_id", …)` — no order, no limit | highest `id` per `match_id` | before the pick |
| Captain's series proposal | `newer`, `features/ktp/result-report-stats-data.ts` | `in("match_id", …)` — no order, no limit | highest `(report_schema_version, revision, id)` | **none** |

The prefix is the literal `analytics-report-dto-v1.`, declared independently in
four of those modules. So the additive guarantee is load-bearing in exactly the
way the top of this file states it: a reader that matches the prefix will be
handed a row from any v1 minor and must treat an absent block as absent.

Four consequences worth knowing before changing anything here:

- **Three readers fetch every row for every match with no order and no limit**
  and only then reduce. The reduction is the whole safety story. Moving or
  dropping `latestReports` would not drop data — it would double-count it: every
  historical revision of a match would be summed into the season totals, the
  player's career line and the weapon aggregates alongside the current one.
- **The list page's fetch is a budget, not a filter.** It reads the 800 highest
  `id`s in the table with no season or time bound, then reduces to one row per
  match and keeps 200. Once the table holds more than 800 rows, the matches
  whose newest row falls outside that window stop appearing — oldest first,
  silently, with no error on either side. The trigger is the table's total row
  count, not any one match's revision count.
- **The one-match page picks before it filters.** If a match's highest-`id` row
  ever carried a non-`v1.` contract, the page would return nothing at all
  rather than fall back to the conforming row underneath it, while the list page
  would still list the match.
- **The captain's series proposal orders by `(schema_version, revision, id)`
  and checks no contract version.** That agrees with the other five only while
  `id` order agrees with schema/revision order. An out-of-order insert — a
  backfill regenerated at an older schema, say — makes the captain-facing
  proposal and the public match page read different rows for the same match.

### What the consumers cannot cover

Row multiplicity and the `null`-not-`0` classes below are handled: the table only
ever accumulates, every reader reduces to one row per match, and a field whose
producer predates the match is `null` with a per-field coverage counter beside it.

The class none of that reaches is **a value that is present, correctly shaped
and wrong** — which is exactly the pre-schema-19 `map_control` and
`progression.flag_differential` described further down. The caveat machinery can
only ever say that a key is absent because a later schema added it, so an
inverted half-1 value passes every check a consumer makes and renders. A served
row below schema 19 is a published match page showing two of its fields
backwards, and the remedy is `report_service generate` plus `report_sync` for
those matches, not a website change.

**Open question, deliberately not answered here:** how many contract versions
and schema versions the site is serving *today*. That is the distinct count over
the rows these readers pick, one per match — not the number of versions this
file documents, which is every version ever cut. The two have no reason to
agree and conflating them has been the standing mistake. It is a single
read-only query against `ktp.match_report`; this file states the row-picking
rule it has to replicate.

## `connection` (v1.13.0, players removed in v1.14.0, `halves` for the private tier in v1.15.0)

Server-level connection quality for this match. **Per-player rows are not here**: ruled 2026-10-11 that a player's own connection numbers (worst-of shares, per-shot ping, engine session) are visible only to that player on their own stats page. The producer's report still carries them under `connection.players[]`; the private player tier reads them there, keyed to the signed-in player. The public block:

```json
"connection": {
  "status": "available",
  "definition": "...", "definition_version": 1, "caveats": ["..."],
  "privacy": "Per-player connection numbers are visible only to that player ...",
  "instruments": {"worst_share": "available", "shot_ping": "available|unavailable|not-recorded", "session": "available|unavailable|not-recorded"},
  "match": {"windows": 221, "window_seconds": 10, "drops_per_window": 4.7, "jitter_worst_avg_ms": 83.5,
            "latency_worst_avg_ms": 168.0, "windows_ge300": 2, "lagcomp_off_windows": 0,
            "maxunlag_hits_per_window": 0.1, "choke_windows": 3}
}
```

- `match.*` is the box: mean drops per window across all clients, mean worst jitter / latency, windows with any client past 300 ms, windows with lag compensation off, rewind-cap hits per window, windows with choke. Nothing in it names or isolates a player.
- `instruments` says which per-player instruments were recording for this match (`worst_share` from `ktp_net_intervals`, every match; `shot_ping` where the shot-detail stream was on — 12-mans all season, officials from 2026-10-10; `session` from `ktp_net_sessions`), so a player's own page can explain a `null` as not-measured rather than zero.
- The per-player rows in the producer's report, for the private tier: `worst_share.{jitter,latency,drops}` as a fraction of the match's 10 s windows in which the player was the **server's worst** client for that gauge (server-relative — a clean server still has a worst client every window); `drops_when_worst`, `latency_spikes_ge300`, `jitter_when_worst_ms`, `latency_when_worst_max_ms`; `shot_ping {shots, avg_ms, sd_ms, max_ms, dropped}` (the player's own round trip at each shot, this match only); `session {seconds, packets, drops, drop_rate_pct, latency_avg_ms, latency_max_ms, jitter_avg_ms, loss_avg_pct, loss_max_pct}` for the connection that **ended during this match**, spanning everything since it connected (`seconds`).
- Not a general stat and not a rating input, on either tier.
- A report built before schema 30 reads `{"status": "unavailable", "reason": "not-in-report", ...}`.
- **`players[].halves[]` (schema 34, private tier only).** One entry per half the engine closed for that player via `ktp_net_flush` (KTP-ReHLDS #48; issued by KTPCvarChecker 7.43 at match start, half end and match end; the warmup `prelive` slice is dropped). Each carries the client's OWN frame time as the server saw it on every command (`msec.p50` = 1000/fps, `msec.max` a hitch), the gap between its move packets (`arr_ms`; steady `msec` with a bursty gap is the upload path, a bursty `msec` is the client), `pps` and `cmds_pkt` (effective cmdrate, and `fps_est = pps x cmds_pkt`), `drops`, `interp_floor`/`interp_cap` rewrites and `stale_delta` (what the client prints as `FlushEntityPacket`), beside `settings` -- the five net cvars the client answered `query_client_cvar` with at that half's live (`why: start`), or the latest answer before the flush. `settings` is what the client DECLARED; `msec` is what it DID. `instruments.client_slice` / `instruments.settings` say whether either stream was recording; `null` means not measured.

```json
"halves": [{"half": "1", "span_s": 1206, "pps": 83.2, "cmds_pkt": 3.0, "fps_est": 250,
            "msec": {"p50": 4, "p95": 5, "max": 41}, "arr_ms": {"p50": 12, "p95": 14, "max": 388},
            "drops": 21, "interp_floor": 0, "interp_cap": 0, "stale_delta": 2,
            "settings": {"why": "start", "cl_updaterate": 102, "cl_cmdrate": 101, "rate": 100000,
                         "ex_interp": 0.01, "fps_max": 250, "cl_lc": 1, "cl_lw": 1}}]
```

## `in_game_result`

The game engine's own team score as relayed in-game by KTPHudObserver
(`source: engine-team-score-v1`). For official matches this is the cross-check;
the authoritative team score is the `hltv-demo` ledger in
`ktp_team_score_observations` (operator ruling 2026-10-05, see
`OFFICIAL_TEAM_SCORE_TELEMETRY.md`). **Neither is the league result.** The league result is the
captain-reported `ktp.match.home_score` / `away_score`, which this pipeline
cannot see and which can differ (forfeits, rulings, replays). `authority` is
always `in_game_team_score`, and `notice` says the same in words.

| Key | Meaning |
|---|---|
| `status` | `complete`, `partial` (published, with a flag), or `unavailable` (no score) |
| `flags` | Why a result is partial or unavailable |
| `team1_score`, `team2_score` | Total at the whistle, in report team numbers |
| `winner` | `1`, `2`, `"draw"`, or `null` when unavailable |
| `halves[]` | `half`, `team1_points` / `team2_points` scored in that half, `team1_cumulative` / `team2_cumulative` at its close, `team1_side` / `team2_side` (`Allies` / `Axis`) played that half |

Team numbers match `players[].team`: the side the team held in the terminal
half, since `ktp_match_players.team` is overwritten each half. Use
`halves[].team1_side` for the side in an earlier half.

Reading rule:

- Scores carry across halves. A half's close is its last `final` row, and the
  match total is the terminal half's close. Points in a half are its close
  minus the previous close.
- The scoreboard resets to 0/0 just after a half opens, before the carry is
  restored. That dip is not a close and is ignored.
- Half 1's baseline is recorded at match start and can still hold warmup
  points. The stream counts as complete only if it contains the 0/0 clear;
  without it the observer joined mid-half and the result is `late-stream-start`.
- `ktp_match_end` states the total in half-1 side terms and is checked that
  way.

Flags:

| Flag | Status |
|---|---|
| `match-end-missing` | partial |
| `observer-root-not-configured`, `observer-stream-missing`, `observer-stream-invalid`, `observer-context-mismatch`, `no-closed-halves`, `replay-source`, `not-in-report` | unavailable |
| `no-score-rows`, `half-set-mismatch`, `side-mapping-unknown`, `missing-half-start`, `missing-half-final`, `late-stream-start`, `half-carryover-mismatch`, `score-regression`, `match-end-disagreement` | unavailable |

The stream is bound to the match by match id, map, match type and the closed
half set in `ktp_matches`. It is read from the observer's settled
`<observer-root>/<match_id>/events.jsonl`, never from a live file.

## `player_halves`

| Key | Meaning |
|---|---|
| `status` | `available` or `unavailable` |
| `reconciled` | `true` when every player's halves add up to `players[]` for every additive column |
| `mismatched_columns` | Columns that did not add up |
| `rows[]` | `name`, `team` (match team number, as above), `half`, `duration_seconds`, and the box-score columns for that half |

A player with no events and no position samples in a half has no row for it.
Assists have no half column at the source and are placed by event time; cap
breaks use their producer half when the archive has one, else event time.
Damage columns, grenade damage included, are `null` for legacy matches without
per-hit damage.

From v1.2.0 each row also carries:

| Key | Meaning |
|---|---|
| `side` | `Allies` / `Axis`: the side the player held that half, from the life ledger. `null` when the ledger has no row for the player in that half, or shows two sides |
| `best_streak` | That half's `kill_streaks` value, `null` when unavailable |

A player's side is constant within a half, so any `player_halves` column split
by `side` is a per-side split.

## `score` / `points_per_minute` (v1.3.0)

`score` is DoD's own objective score (`ktp_match_stats.score`), **not** a
capture count. A capture is worth 1 or 2 points depending on the flag's own
player requirement, so a player with 4 captures on a 2-point flag shows
`score: 8`. See `dod-objective-score-semantics` for the per-map point values.
`points_per_minute` is `score * 60 / duration_seconds`, `null` when duration
is 0.

`teams[].score` is the sum of its players' `score`; `teams[].kills_per_minute`
and `.points_per_minute` divide the team total by the match's own
`duration_seconds` (not summed per player, since every player shares the same
match clock). `map_profiles[].kills_per_minute` / `.points_per_minute` do the
same across every match played on that map: total kills or points across all
matches, divided by their total duration.

`score` and the three `grenade_*` columns are **not** included in
`player_halves.reconciled` -- unlike the columns that are, they compare a
per-half sum against `ktp_match_stats` half=0, which the daemon writes as its
own independently pre-summed total rather than deriving it the way this
report derives the half rows, so a mismatch there would not mean what a
kills/damage mismatch means.

## `grenade_kills` / `grenade_damage` / `grenade_damage_taken` (v1.3.0)

Frags and damage whose weapon is `grenade`, `grenade2` or `mills_bomb`.
`grenade_damage` / `grenade_damage_taken` only count damage between opposing
teams, matching `damage_dealt` / `damage_taken`; a grenade kill or damage
instance against your own team is not counted in either (it lands in
`team_damage` alongside every other friendly-fire source instead). Both
`_taken` columns are `null` wherever `damage_taken` is (legacy matches with
no per-hit damage).

Grenade *detonation* locations are `spatial.grenade_detonations` (v1.24.0,
schema 49): the server records every grenade entity leaving the world with its
position, and that removal is the detonation. Grenade *kill* locations were
already public through `spatial_layers.frag_vectors` (`weapon` per line) since
2026-09-09. The two answer different questions: where grenades go off, and
where they killed.

## What `damage_dealt` is not comparable to

`players[].damage_dealt` is **opponent damage only**. `ktp_match_stats.damage`
is **every hit the attacker landed**: the ingest query in `KTPHLStatsX`
`doEvent_KTPMatchEnd` groups `ktp_damage_events` by `attacker_id` with no victim
join and no team predicate, and that table records enemy, team and self hits
alike. So the two figures are different quantities and the ingest one is
necessarily the larger. Comparing them is how one match's 6621 against 6460 was
carried as an open question for a season (`KTPInfrastructure`#780); the deficit
there sat inside the range self damage alone covers, before friendly fire was
counted at all.

The comparable quantity is the whole partition:

```
damage_dealt + team_damage + self_damage  ==  ktp_match_stats.damage (half=0)
```

Both sides are roster-scoped -- the ingest `INSERT` selects `FROM
ktp_match_players` -- so the identity is well formed over the roster and a
player absent from it is on neither side.

Two `quality` checks assert it, on a match with per-hit damage and a cache to
compare against:

| check | asserts |
|---|---|
| `damage_reconciliation` | the identity above. `WARN`, not `PASS`, when `ktp_match_stats` half=0 carries no damage figure at all -- the daemon writes `NULL` for a half with no ledger rows, so an absent figure is not a cached zero. Also `WARN` when a per-hit row is tagged for a different match (`producer_match_id` set and unequal to `match_id`): the ingest total sums the ledger by `match_id` and counts it, while `player_match_fact.sql` treats `producer_match_id` as authoritative and leaves it out of this box score, so the two totals differ by design and a `FAIL` would name the wrong cause. The daemon has written `match_id` from a validated producer tuple since `KTPHLStatsX` `ea42b79`, so such a row is historical or injected, not something current capture produces Also `WARN` on a mismatch when a half was abandoned and replayed, because the ingest total may count both attempts. |
| `damage_partition_exhaustive` | that no per-hit row reaches no column. The three arms in `player_match_fact.sql` read the teams through `LEFT JOIN roster`, so a hit whose victim is off the roster leaves both `victim.team <> r.team` and `victim.team = r.team` at `NULL`: neither arm fires, the damage lands in no column, and the ingest side counts it. `damage_taken` and `grenade_damage_taken` carry the mirror hole through the attacker |

`damage_balance` is blind to all of this by construction: it compares dealt
against taken, both of which lose the same rows.

**No fourth published column, deliberately.** Folding unresolved-side damage
into `damage_dealt` would make the numbers agree and the meaning wrong, and a
fourth column is a contract change -- a `contract_version` row and every
consumer -- so the hole is reported as a check result rather than published.
Adding the column stays open; what is closed is the silence.

## `key_moments` (v1.4.0)

`definition: highlight_windows_v1`. The match's highlight windows: clusters of
kills and flag events on the `flag_swing_v1` timeline, ranked by the momentum
they moved. A coarse, derived list — at most `parameters.top_n` windows — and
the single source every consumer should read: the report page's key-moments
section, the HLTV viewer's deep links (a window's `start` is the game time the
anchor converts to demo time), the post-match message's "best moment", and the
clip pipeline. Re-ranking on the site means the site and the report disagree.

It is not the event stream. The per-event timeline stays private; this block
carries no ids, no positions, and no per-kill detail.

| Key | Meaning |
|---|---|
| `status` | `available` / `unavailable` (flag swing unavailable or timeline empty) |
| `definition`, `definition_version`, `parameters` | Ranker settings as run: `merge_gap`, `pad_before`/`pad_after`, `min_len`/`max_len`, `max_cameras`, `multikill_bonus`, `objective_bonus`, `top_n`; `ranker: flag_swing_v1`; `clock: producer_game_time` |
| `windows_total` | Windows found before `top_n` truncation |
| `windows[]` | `rank`; `half`; `start`, `end`, `duration`, `peak_at` (game seconds within the half); `kinds` (`frag`, `flag`); `events`; `swing` (sum of \|delta\|), `peak_delta`, `score` (swing plus bonuses); `summary` (e.g. `4k by SILVERBACK cK-, 5 flag events`); `involved[]` |
| `windows[].involved[]` | Up to `max_cameras` players by `name`, `team`, `involvement` (kills 1.0, deaths 0.4). The first entry is the window's dominant killer and the camera the reel uses. **Empty for flag-only windows** — flag events carry no player ids; consumers fall back to a director view. |

Ranking is on uncalibrated `flag_swing_v1` deltas, so order is comparative,
not absolute. A window longer than `max_len` is centred on its peak event
rather than truncated from the start.

## `plays` (v1.6.0)

`definition: plays_v1`. Each player's two or three most valuable plays and
the match's top three. The dunce — the single worst decision of the match —
is computed in the private block and deliberately **not published**: it is
end-of-season material, not a match-page label.
`key_moments` answers "what were the big moments"; this answers "what did each
player do that mattered". Same currency (`flag_swing_v1` deltas, signed from
the player's side: kills and credited caps for them, their own deaths against
them), plus one thing the timeline cannot see: **excursions** — stretches of a
life spent alone behind the enemy's lines, from position samples — which
become plays of their own, merged with whatever events fall inside them and
charged an exposure cost for the time the team played a man down
(`parameters.absence_rate` per minute).

| Key | Meaning |
|---|---|
| `status` | `available` / `unavailable` (flag swing unavailable or timeline empty). Excursions missing (no positions, replay mode) leaves plays available without excursion-based entries. |
| `definition`, `definition_version`, `parameters`, `caveats` | As run: `merge_gap`, `excursion_slack`, `absence_rate`, `per_player`, `match_top`, `dunce_floor`, `sneak_seconds`, `attempt_distance`; `valuer: flag_swing_v1` |
| `plays_total` | Plays built before ranking (positive and negative) |
| `match_top[]` | The `match_top` highest-value plays across all players, `rank` 1..n |
| `per_player[]` | `name`, `team`, `plays[]` — that player's positive-value plays, best first, at most `per_player`; empty when they have none |
| play | `name`, `team` (report team), `side` (engine side that half), `half`, `start`/`end`/`duration`/`peak_at` (game seconds), `value` (= `event_value` + `exposure`), `kills`, `deaths`, `caps`, `capout_denials`, `excursion` (`duration`, `min_teammate_distance`, `closest_flag`, `closest_flag_distance` — or `null`), `tags`, `summary` |
| `tags` | `cap`, `solo cap`, `sneak cap` (excursion ≥ `sneak_seconds` before the touch), `cap-out denial` (the flag was taken from a side holding all but one), `Nk` (N ≥ 3), `collapse` (excursion with ≥2 kills, no cap), `attempt` (excursion within `attempt_distance` of a rear flag, no cap), `loiter` (excursion, nothing), `death`, `died for nothing` |

Values are comparative, not absolute, and today a kill is worth far less than a
cap (the baseline's alive term divides by the full roster), so cap plays
dominate. The deposit/payout momentum ledger and counterfactual denial pricing
(coordination workstream `infra-hidden-value-plays`) are the intended upgrade:
they change the numbers and the ranking, not the shape of this block.

The private `shadow_explorations.plays.dunce` (the worst play: by preference a
wasted excursion that took no flag, else a death costing more than
`dunce_floor`) exists for an end-of-season reel. Do not surface it per match.

## Reports built before schema 18

`plays` reads `unavailable`; `key_moments` and everything older is unchanged.
Reports regenerated at schema 18 also carry corrected `ratings.flag_swing`
player credit for caps (see the version table).

## `progression` (v1.5.0)

`definition: progression_v1`. Cumulative series over each half — the data
behind a kills-over-time chart — computed once here so the site, the HUD and
any post-match message draw the same line. The site must not re-derive these
from events; it never has the events.

Three per-player metrics and one per-team metric. `players[]` rows are
`{name, team, half, metric, points}`; `teams[]` rows are `{team, half, metric,
points}`. `points` is `[[game_time, cumulative], ...]`, always starting at
`[0, 0]` (for `flag_differential`, starting at the kickoff differential).

**The x-axis is `game_time` within the half.** Each half is its own map load
and the producer clock restarts, so halves are separate panels (or one axis
with a marked boundary). There is no round index; DoD has none, and none is
invented.

| Metric | Counts |
|---|---|
| `kills` | Frags with a producer clock where the killer is on the other team — team kills and suicides excluded, matching the box score's `kills` |
| `deaths` | Every frag with a clock where the player is the victim |
| `damage` | `damage_capped` dealt to the other team, from per-hit rows; only when per-hit damage with a clock was captured (`available.damage`) |
| `flag_differential` (team) | Flags held by team 1 minus team 2, seeded with the same spawn ownership `flag_swing_v1` uses; team 2's series is the negation. Translated to report-team convention (v1.7.0) — computed in raw engine side, then re-keyed per half through `scripts/report_team_convention.py` before this block is stored; a half the resolver can't decide is dropped, not mislabeled |

| Key | Meaning |
|---|---|
| `status` | `available` / `unavailable` (no timed source captured) / `timed_metrics_suppressed` (replay-sourced) |
| `available` | Per metric, whether its source was captured for this match. A missing metric is absent from `players[]`, never a flat zero series |
| `coverage` | `frags_with_clock` / `frags_total`, `damage_with_clock` / `damage_total`. A final point can trail the box score when some events carry no clock; this says how many |
| `metrics`, `team_metrics` | The metric names present in this version |

Every rostered player gets a series for every available metric in every half
seen, even when it is only `[[0, 0]]` — zero kills is data, a missing series
would read as no data.

**Not in v1, deliberately:** cap participation (its per-event rows are keyed
on wall clock, not game time) and cap breaks (no fact query loads per-event
break rows). Both are additive follow-ups.

## `capouts` (v1.7.0)

Completed cap-outs — a flag transition that leaves one side owning every
flag on the map. Distinct from `plays`' `cap-out denial` tag (a cap that
broke an *imminent* one): this is the completed event. Report-team
convention.

| Key | Meaning |
|---|---|
| `status` | Follows `flag_swing`'s own status — capouts is a byproduct of its event stream, same availability |
| `events[]` | `{half, game_time, team}`, one per completed cap-out. A half with more than one round can have more than one |

## Half 1's `map_control` and `progression.flag_differential` before v1.7.0

DoD swaps Allies/Axis at halftime; `map_control` and `flag_differential`
computed in raw engine side (1 = Allies, fixed all match) rather than
report-team convention, so both were silently backwards in half 1 of
every two-half match — report team 1's terminal-half slot is guaranteed
the *other* engine side in half 1. Fixed at v1.7.0 / schema 19 by
translating both at the producer, before `shadow_explorations` is
stored; no website change needed. `flag_swing`'s own math (`p_allies()`
alive term, per-kill `team_sign` attribution) had the equivalent defect
and was fixed separately at schema 17 (2026-09-18, KTPInfrastructure#455)
— this is the remaining presentation translation, not a re-fix of that.

## Reports built before schema 19

`capouts` reads `unavailable`. `map_control` and
`progression.flag_differential` carry the old, backwards half-1 values
(see above) until regenerated.

## `box_score_scale` (v1.5.0)

Fill-bar normalisation for `players[]`, computed once here so a second
consumer cannot drift from the first. Operator ruling 2026-09-16: the
denominator is the max across **all players in the match** (`scope:
all_players`), not within the player's own team.

`fields` has one entry per numeric `players[]` field:

| Key | Meaning |
|---|---|
| `max_in_match` | The bar's denominator: the largest value any player posted. A consumer's fill is `value / max_in_match`. `null` when no player has a value |
| `higher_is_better` | `false` for `deaths`, `damage_taken`, `team_kills`, `suicides`, `grenade_damage_taken`. The bar still scales on the max (it says "how much"), but a full bar is not an achievement and the star goes the other way |
| `best` | Names holding the match-best value — the max, or the min where `higher_is_better` is false. Ties keep every name; empty when no value. A consumer's `is_match_best` is "name in best" |

## `assists`, `cap_breaks`, `capture_credits` before their producers (v1.10.0)

Each of these counts comes from a producer that started partway through the
archive. A match or half that ended before the producer's first event
anywhere in the archive was never measured, so the column is `null` in
`players[]` and `player_halves.rows[]`, and `kda_ratio` is `null` with
`assists`. A `teams[]` total is `null` when every player on that team is.
A covered match with no such events reads `0`, which is a real zero.

Production producer start (first match carrying events, league-local time):
assists, cap breaks, per-hit damage and position samples
2026-08-21 21:10; capture credits (`ktp_flag_captures`) 2026-08-15 16:25.
Kills, deaths, headshots, team kills, suicides, shots and hits come from
tables that predate the whole archive and stay filled.

Only a rebuilt report changes: one built before this keeps its zeros. The
report schema did not move, and `contract_version` is stamped when the DTO is
made, so neither tells an old build from a new one.

## Damage before the per-hit ledger (v1.11.0)

`ktp_damage_events` began partway through the archive (production: the first
match carrying it started 2026-08-21 21:10 league-local). The table exists for
every match the live database holds, so the choice is made per match: a match
is covered when the ledger has a row for it or any row at or before its end.

An uncovered match publishes:

| Key | Value |
|---|---|
| `players[].damage_dealt` | From the legacy sources: `ktp_match_stats` half=0 and `hlstats_Events_Statsme`, reconciled as `quality` check `legacy_damage_source` reports. `null` when the two disagree and neither is corroborated |
| `players[].damage_per_minute`, `.damage_per_life` | From that `damage_dealt` |
| `players[].damage_taken`, `.damage_differential`, `.grenade_damage`, `.grenade_damage_taken` | `null` |
| `teams[]` `damage_taken`, `team_damage`, `damage_differential`, `grenade_damage`, `grenade_damage_taken` | `null`; `damage_dealt` is the sum of the players' |
| `player_halves.rows[]` damage and grenade damage | `null` (legacy damage has no half) |
| `weapons[].damage_dealt`, `weapon_sides.rows[].damage_dealt` | `null` |
| `progression` damage | absent (`available.damage` false) |

A covered match is unchanged, and a covered match with no hits reads `0`. Only
a rebuilt report changes; one already stored keeps its zeros until it is
regenerated at schema 25.

## Reports built before schema 11

`kill_streaks`, `weapon_sides`, `duels_by_side` and `player_classes` read
`status: unavailable` with flag `not-in-report`, and `players[].best_streak` is
`null`. Render them as unavailable, never as zero. Matches before the life
ledger existed (all of S9) build at schema 11 with `status: unavailable` and a
source flag.

## Reports built before schema 12

`score`, `points_per_minute` and the three `grenade_*` columns are plain
numeric columns, not a status-wrapped block -- a report built before schema
12 simply has no key for them, so `players[]`, `teams[]` and
`player_halves.rows[]` read `null` for all five rather than `0`. Same
render-as-unavailable rule as above. `report_service generate` only
regenerates a match automatically when it has no report at the current
schema at all; an already-published match keeps its old schema's payload
until explicitly regenerated (`generate <match_id> ...`).

## `kill_streaks`

`definition: kill_streak_v1`. A kill streak is the number of enemy kills a
player makes between two of their own life ends within one half.

- Counts frags (enemy kills). Teamkills never count.
- Resets on every end of the player's life: death to an enemy or a teammate,
  suicide, world death, disconnect. A teamkill BY the player does not reset,
  and a respawn without a recorded death does not reset.
- A half always resets. The match value is the best half.
- A kill landing after the killer's own death (a grenade) counts toward the
  counter as it stands then, which the death has already reset.
- A kill and the killer's own death on the same tick: the kill is first.

| Key | Meaning |
|---|---|
| `status`, `flags` | `available` / `unavailable`. Flags: `source-not-captured`, `no-life-boundaries`, `no-frag-clock`, `not-in-report` (unavailable); `unordered-frags`, `kills-without-life-boundaries` (available) |
| `coverage` | `ordered_frags` (producer clock), `recovered_frags` (time taken from the victim's death within 2 s), `unordered_frags` (left out of runs), `kills_after_own_death` |
| `rows[]` | Per player per half: `name`, `team`, `half`, `side`, `kills` (all frags, unordered included), `best_streak`, `streaks_3_plus` (runs of 3 or more), `lower_bound` |
| `players[]` | Per player: `name`, `team`, `best_streak` (match), `by_side` (`Allies` / `Axis` best, `null` if not played), `lower_bound` |

`lower_bound: true` means a frag of that player's could not be placed in time,
so the published streak may be understated by it. `best_streak` is `null` only
when the player has kills but no life boundary at all in that half.

## `outnumbered_kills` and `fight_clutches` (v1.19.0)

Two stats, ruled 2026-10-05. **Show them separately and never add them
together**, and do not present either, or both, as one "clutches" total. The
rare one is what players mean by the word; the common one is the one with
enough volume to rank. Measured on 40 two-half matches (2026-10-20 onward):
4,491 outnumbered kills out of 24,763 evaluated (18.1%), against 8 fight
clutches in 1,489 evaluated windows.

DoD respawns in waves, so a side is never eliminated and the Counter-Strike
"last alive wins the round" has no direct analogue. Both stats read the life
ledger (`ktp_life_events`) for who is alive; S9 and earlier have no ledger and
read `unavailable`.

### `outnumbered_kills`

`definition: outnumbered_kill_v1` (`scripts/outnumbered_kills.py`). An enemy
kill made while living enemies outnumbered the killer's side by 2 or more.

- Counts the same frags as the box score and `kill_streaks`. Teamkills never
  count.
- The state is read just before the kill: a boundary at the kill's own
  `game_time` has not happened yet, so the victim still counts as alive.
- Sides are read from the ledger per half, so a halftime swap needs no
  translation.
- The killer always counts on their own side, alive or not. A grenade that
  lands after its thrower died is judged as if they were still standing,
  rather than as one more player down.
- Outnumbered: living enemies minus (living teammates + the killer) is at
  least `parameters.margin` (2).
- A player with no boundary in the half, or whose first is a later spawn, is
  not alive. A kill is censored only when a player who must have been alive
  (first boundary that half is a later death) has no boundary yet, or when
  the killer's side is unknown.

| Key | Meaning |
|---|---|
| `status`, `flags` | `available` / `unavailable`. Flags: `source-not-captured`, `no-life-boundaries`, `no-frag-clock`, `not-in-report` (unavailable); `unordered-frags`, `censored-kills` (available) |
| `parameters` | `clock`, `state`, `margin`, `killer_counted`, `unknown_liveness` |
| `coverage` | `kills`, `evaluated`, `censored`, `unordered` (no producer clock and no recoverable victim death) |
| `rows[]` | Per player per half: `name`, `team`, `half`, `side`, `kills`, `outnumbered_kills`, `lower_bound` |
| `players[]` | Per player: `name`, `team`, `kills`, `outnumbered_kills` (sum of halves), `by_side`, `lower_bound` |

`lower_bound: true` means a kill of that player's was censored or could not be
placed in time, so the count may be understated by it. As a rate, divide by
`kills`, not by matches.

### `fight_clutches`

`definition: fight_clutch_v1` (`scripts/flag_fights.py::build_clutch_shadow`).
A flag fight (one objective-attempt window) that the player's side won with
the player as its only living member at the window's close, against 2 or more
living enemies. The winner is the capturing team on a capture and the
defenders on a stop.

- Liveness is read at the window's close, from the same ledger.
- A roster member with no boundary in the half, or whose first is a later
  spawn, is not alive. A window is censored only when a player who must have
  been alive has no boundary yet.
- Before schema 41 one absent roster member censored every window of the half
  (104 of 1,493 windows on the measured set, against 4 now). A report built
  before 41 therefore reads `status: unavailable`, flag `not-in-report`.

| Key | Meaning |
|---|---|
| `status`, `flags` | `available` / `unavailable` / `timed_metrics_suppressed` (replay source). `flags` carries the producer's caveats |
| `parameters` | `clock`, `winner`, `min_living_enemies`, `unknown_liveness`, `absent_from_half` |
| `coverage` | `evaluated_windows`, `censored_windows` |
| `events[]` | One per clutch: `half`, `flag_name`, `name`, `team`, `against` (living enemies at close), `kind` (`capture` / `stop`) |
| `players[]` | Players with at least one: `name`, `fight_clutches` |

`players[].fight_clutches` in the box score is `0` for a player the producer
evaluated and did not credit, and `null` when it could not run.

## `kill_detail` (v1.23.0)

Per player, two facts about the kills they made on an enemy: how far away the
victim was, and where the hit that killed landed. It is a stat line. It is in
no rating.

- **Distance** is the straight line between killer and victim when the kill
  was recorded, in map units (`scripts/fps_stat_explorations.py::build_weapon_engagement_shadow`,
  `player_profiles`). For a grenade it is the distance at the explosion, not at
  the throw.
- **Hit location** comes from the per-hit feed, not from the kill row, which
  holds only a headshot flag. The killing hit is the hit by the same attacker
  on the same victim in the same half nearest the kill on the game clock, at
  most 0.25 s away (`build_kill_hit_location_shadow`). On Season 10 officials
  78,191 of 78,256 kills match a hit, and the `head` count (11,354) agrees with
  the headshot flag (11,358).
- `arms` is the largest group in this game: 44% of located killing hits. A
  player holds the weapon across the chest, so the left arm covers the torso.
  Three stored sources agree on that split. It is not a sign of poor aim, and
  a page should not present it as one.
- A killing hit with no body location is almost always an explosion (a
  grenade or a mortar). It is counted in `hit_unlocated_kills`, outside every
  group.

| Key | Meaning |
|---|---|
| `status` | `available`, `partial` or `unavailable` for the block. The two halves have separate sources, so gate each on its own status |
| `distance_status` | Needs kill coordinates on the kill row |
| `hit_location_status` | Needs the per-hit damage feed with its game clock. `partial` when some kills matched no hit |
| `flags` | `not-in-report` for a report built before schema 48 |
| `unit` | `goldsrc_map_units` |
| `distance_bands[]` | `label`, `from` (inclusive), `below` (exclusive; `null` for the last band): `close` under 512, `medium` under 1024, `long` under 2048, `very_long` |
| `hit_groups[]` | `head`, `chest`, `stomach`, `arms`, `legs`, in display order |
| `players[]` | One per player with an enemy kill, below |

| `players[]` key | Meaning |
|---|---|
| `name` | Player name at the match |
| `kills` | Enemy kills counted. Self kills and team kills are left out |
| `distance_kills` | Kills with a usable distance; the denominator for the bands |
| `median_distance` | Median over `distance_kills`. `null` with none |
| `distance_band_kills` | Kills per band label |
| `hit_located_kills` | Kills whose killing hit has a body location; the denominator for the groups |
| `hit_unlocated_kills` | Kills by a hit with no body location |
| `hit_group_kills` | Kills per group. `kills` minus located minus unlocated is the kills that matched no hit |

Counts are published, not shares, so a season total is a sum over maps. A
median is not: build a season distance line from the band counts.

## `weapon_sides`

Kills, headshot kills, shots, hits and opponent damage per player per half per
weapon, filed under the side the PLAYER held that half, never the weapon's
faction: a picked-up enemy weapon stays on the player's side.

| Key | Meaning |
|---|---|
| `status`, `flags` | as above |
| `reconciled` | `true` when the rows sum back to `weapons[]` for every column |
| `mismatched_columns` | Columns that did not |
| `unsided_kills` | Kills in rows whose `side` is `null` |
| `rows[]` | `name`, `team`, `half`, `side`, `weapon`, `kills`, `headshot_kills`, `shots`, `hits`, `damage_dealt` (`null` for legacy damage) |

## `duels_by_side`

`duels[]` split by the side the killer held. Cross-team cells only, as in
`duels[]`, so the `kills` of cells with the same `killer` and `victim` sum to
that pair's `duels[]` value.

| Key | Meaning |
|---|---|
| `reconciled` | `true` when the split sums back to the duel matrix |
| `unsided_kills` | Kills filed under `killer_side: null` |
| `cells[]` | `killer`, `victim`, `killer_side`, `kills` |

## `player_classes`

One row per player per half per class id, from the class read at spawn.

| Key | Meaning |
|---|---|
| `rows[]` | `name`, `team`, `half`, `side`, `class_id`, `class_code`, `class_name` (`null` when the id is not in the mapping), `lives`, `kills`, `deaths`, `headshot_kills` |
| `coverage` | `lives`, `lives_mapped`, `kills_classed` / `kills_unclassed`, `deaths_classed` / `deaths_unclassed`, `unmapped_class_ids` |

- `lives`: consecutive spawns with no death between them are one life, owned by
  the later spawn's class (the go-live baseline followed by the real spawn, or
  a class-change respawn).
- `kills` and `deaths` use the player's class at their latest spawn at or
  before the frag, so a grenade landing after its thrower died counts to the
  class that threw it. A frag with no time is `unclassed`.
- A class row's kills include picked-up weapons; `weapon_sides` is where
  weapons live.
- No accuracy per class: shots carry no class or time at the source.
- Class ids and labels: `config/analytics/dod_classes.toml`.

## `ratings.ktpr_v2.display_scale`

`parameters` describes the model, including `normalization:
per_match_z_scores`. That is true of `components` but not of the published
`rating`, which is already rescaled. `display_scale` says what each published
field actually is:

| Key | `kind` | Meaning |
|---|---|---|
| `rating` | `floored_index` | `max(floor, center + per_z * z)` with the block's `center` (100), `per_z` (15) and `floor` (50). Render as published; a second transform saturates it. |
| `components` | `raw_z_score` | Per-match z-scores, mean 0, negative below average. A consumer that must not show negatives maps these itself. |

The season aggregate (`report_service aggregate`) carries its own
`display_scale`: `rating` and `sos_rating` are `floored_index` with the same
numbers, and `se` is `raw_z_score` (a spread in z units, not rescaled).

### Stat baselines (`stat_baselines` season aggregate)

What a typical player-map looks like across the season's pooled reports: one
row per player per match with at least `min_observed_seconds` observed. It
holds distributions only, no names and no ids.

| Key | Meaning |
|---|---|
| `overall` | One distribution per stat over every row: `n`, `mean`, `sd`, `p10`, `p25`, `p50`, `p75`, `p90`. |
| `maps[]` | The same distributions for the rows on one map, with `matches`, `player_maps` and `low_sample`. |
| `classes[]` | The same for rows whose player spent the most lives on `class_code` in that match. |
| `stats.<stat>.source` | `published`: the value is `players[].<stat>` as the report publishes it. `per_observed_minute`: a count times 60 over `players[].observed_seconds`. |
| `stats.<stat>.share_explained` | Adjusted share of the stat's variance that the `map` mean and the `class` mean account for, `null` when it cannot be computed. |

Compare a stat against the grouping that moves it. The map moves pace and
objective stats (points, captures, deaths, kills, damage); the class moves
accuracy, headshot rate, assists and grenade damage. `share_explained` says
which, so a page does not present a per-map accuracy comparison as meaningful.

`low_sample` is true below `low_sample_below_player_maps` rows; show such a
cell as thin or not at all. A player changes class with the side, so
`classes[]` is the class of the larger half of their lives, not of every life.

This kind has no per-division grouping, because the report host does not know
a match's division. That grouping is its own kind, below.

### Stat baselines by division (`stat_baselines_division` season aggregate)

Built by the weekly MMR job, which reads each fixture's division from the
website, and imported on the report host with `report_service import-mmr`
like the ratings. Same rows, same stats and the same distribution shape as
`stat_baselines`, for one season (`season_number`), regular season and
playoffs pooled.

| Key | Meaning |
|---|---|
| `divisions[]` | One row per division: `division`, `matches`, `player_maps`, `low_sample`, `stats`. |
| `class_divisions[]` | One row per division and main class: `division`, `class_code`, `player_maps`, `low_sample`, `stats`. Many of these are thin; honour `low_sample`. |
| `stats.<stat>.share_explained.division` | Share of the stat's variance the division mean accounts for. |

Raw rates barely differ between divisions, because each division plays
itself. A division row places a player among the people they play against; it
does not compare the strength of two divisions.

### KTPR placement by division (`ktpr_division_bands` season aggregate)

Built by the weekly MMR job and imported with `report_service import-mmr`,
like the division baselines. It places each player's season KTPR among the
players of their division. The season value is the leaderboard's own method
(`method_version`) run over the per-map ratings in the published reports, so
it is the `leaderboard_ktpr_v22` rating, not a second one.

| Key | Meaning |
|---|---|
| `min_maps` | Maps a player needs in a division to be placed there. |
| `labels[]` | The named groups, highest first: `label` and the `min_percentile` that earns it. Only top groups are named. |
| `rated_players`, `placed_players` | Players with a season value, and how many of them are placed in a division. |
| `divisions[]` | One row per division: `name`, `played` (players with a rated map there), `players` (placed), `withheld` (under `min_maps`), `rows`. |
| `rows[]` | Placed players, best first: `name`, `maps` (in this division), `rating` (display scale, as `display_scale.rating`), `rank`, `percentile`, `label` or `null`, `recent_rating` or `null`. |
| `recent_maps` | How many of a player's latest maps in the division `recent_rating` averages. |
| `recent_margin` | What an average of `recent_maps` maps moves by on luck alone, in rating points: one standard error, from the spread of a single map's rating around its player's own mean. `null` when `recent_rating` is withheld. |

- `name` is the name the match reports publish: the league alias, or the
  in-game name of a player the league does not know. No ids.
- `percentile` is the share of the division's placed players the player rates
  above, with ties counted half. The best of 50 reads 99, never 100.
- A player with maps in two divisions is placed in each one where they reach
  `min_maps`.
- Show the percentile inside the division only. A division's teams play only
  each other, so the season value does not rank a Gold player against a
  Bronze player, and neither does this.
- Provisional, like the leaderboard: recomputed from the whole season on
  every weekly run.
- `recent_rating` is the plain average of the per-map ratings the reports
  publish for the player's latest `recent_maps` maps in the division, ordered
  by the report's start time. It is not the season method: no opponent
  adjustment and no shrinkage, so do not subtract one from the other.
- Show `recent_rating` with `recent_margin`, and do not derive a direction
  from it. On a full season the last five maps predicted the next map worse
  than all earlier maps did, and a rise or fall against a player's earlier
  maps was as common as chance makes it. It describes the last five maps and
  nothing after them.
- `recent_rating` is `null` for every row when any report lacks a start time.

### Per-minute count components (`definition_version` 2, schema 43)

Operator ruling 2026-11-27: a player who subbed in for part of a match is not
penalised, and overtime does not inflate. `multikill` and `swing` are counts,
so from v2 each is divided by the player's observed minutes
(`players[].observed_seconds` / 60) before z-scoring; `output` and `kast_f`
are already rates and are unchanged. `parameters.count_components_per` says
which rule the match got:

- `observed_minute`: divided. The divisor is floored at
  `parameters.minimum_observed_seconds` (300) -- a rate over a minute of play
  is noise, so a cameo is floored, not dropped. A player with no observed time
  in a match where others have one is divided by the full match, the largest
  divisor he could have.
- `match_no_observed_time`: no player was sampled (a match before position
  samples), so counts stay raw, exactly as v1.

z-scores are scale-invariant, so a match where every player was observed for
the same time rates exactly as v1 did. A season mixes v1 and v2 rows until
reports regenerate; `definition_versions` on the aggregate lists both. The
class swing offsets (`config/class_swing_offsets.json`) were fitted on v1
swing and are owed a refit once reports regenerate at schema 43.

### KOST-F (`kost_f_pct`, schema 47)

KAST-F counts a flag fight for every player who did not die in its window,
so a player at the other end of the map is credited for each one. KOST-F
closes that. A fight counts for a player who, inside the fight's window:

- got a kill, or
- got an assist, or
- made an objective action (a capture credit or a cap break), or
- died and was traded, or
- survived and dealt damage to an enemy.

Team damage and self damage do not count as damage dealt. An objective action
counts even when the player then dies untraded.

Both figures are published on every rated player row, so a refit can compare
them on the same matches. KOST-F is in no rating: `kast_f` stays the KTPR
component, at weight 0.

`kost_f_pct` is `null` when KAST-F is, and also when the match has no per-hit
damage feed or no cap-break feed. A missing feed would read as "took no
part", which is a penalty, not missing data.

### Fitted weights (`definition_version` 3, schema 46)

Operator ruling 2026-12-28: the blend weights are fitted to which team won the
map, not hand-set. `parameters` carries them: `swing_weight` 0.55,
`output_weight` 0.45, `kast_weight` 0 and `multikill_weight` 0. `calibration`
is `fitted_to_map_result`.

- No key is added or removed, so the contract version does not change.
- `components` still carries all four. A component at weight 0 is measured and
  shown, and is not in `rating`. Read the weight from `parameters`; do not
  assume a listed component contributes.
- `rating` moves for every player in every match. A season mixes definition 2
  and 3 rows until reports regenerate; `definition_versions` on the aggregate
  lists both.
- A match where only zero-weight components had a source is `unavailable`.
- The ratings stay provisional: the fit is on one season, and the same
  walk-forward test on the next season alone is the out-of-sample check.

## `lane_analytics.depth_profiles`

`units` names the unit of each player field:

- `mean_depth`, `depth_sd`: a fraction of the lane, the polyline through the
  map's flag origins in flag order. 0 is the player's own end and 1 the enemy
  end for that half. Every sample is clamped to [0, 1], so a value is never
  outside that range, and a player behind their own last flag reads 0. Showing
  it as a percentage of the lane is correct. It is not a fraction of the map.
- `lateral_mean`: mean perpendicular distance from the lane, in world units.
