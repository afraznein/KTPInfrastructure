# LAN match reports: the nightly batch

Box score, weapons and duels for every match of a LAN day, shown on
`/reports/` in lan-web. Built by `sites/lan-web/tools/build_lan_reports.py`
from `scripts/build_public_report_v1.py` (report contract 1.3.0).

## The rules this follows

- **One batch per day, after that day's last match.** Never per match, and
  never while a game is live: the tool refuses if any half is still open on
  the stats box.
- **`--day` is the date a match started on**, in the stats database's clock. A
  map that starts after midnight belongs to the next day's batch. In 2027 the
  Friday rounds and the Saturday-evening Play-in can both run late: check the
  dry run's list against what was played before releasing.
- **Official `.ktp` and `.ktpOT` matches only** (types 0 and 4, the league's
  set). A scrim, a 12-man, a draft, a draft overtime, or a match with no type
  recorded is held, not published. `--include <match>` builds one on purpose.
- **One bad match does not stop the night.** A match with a half that never
  ended is held and the rest build. `--exclude <match>` holds any match by
  hand.
- **Public nightly, after a staff look.** A new batch is visible to staff
  only. The public sees a day once `stats_published` is on **and** staff have
  released that day's batch.
- **Nothing is served from the site folder.** Reports live in
  `ktp_lan.lan_match_reports`, and every report route checks the publish flag
  before it reads anything.

## Before the event

1. Migrations `0022_match_reports.sql`, `0033_report_scope.sql` and
   `0036_report_pooling.sql` applied (`python migrate.py`).
2. `LAN_EDITION` set to the event's edition (for 2027, `philly-2027` or
   whatever the roster rows carry). The site gate follows it, so the event's
   stats board is withheld until `stats_published` is on.
3. Rosters loaded with SteamIDs in `lan_players`, so the batch can name
   players. A player not on the roster shows under their in-game name, and a
   name the report's name check rejects shows as `Player N`.
4. A KTPInfrastructure checkout at `origin/main` on the box that runs the
   batch, with `pip install -r sites/lan-web/requirements.txt` (the batch
   needs `jsonschema`). The batch loads the generator from that checkout; set
   `LAN_REPORT_GENERATOR` to its path if the tool runs from elsewhere.
5. A read-only MySQL user on the stats database, in the batch's environment:
   `LAN_STATS_DB_HOST`, `LAN_STATS_DB_PORT`, `LAN_STATS_DB_USER`,
   `LAN_STATS_DB_PASSWORD`, `LAN_STATS_DB_NAME` (default `hlstatsx_lan`). The
   batch writes to `ktp_lan` with lan-web's own `LAN_DB_*` settings.
6. The stats database records assists and cap breaks. The batch counts them
   from the match record (`hlstats_Events_PlayerPlayerActions` with action
   `assist`, `hlstats_Events_PlayerActions` with action `cap_break`), and
   HLStatsX discards an action it has no `hlstats_Actions` row for. Apply
   KTPHLStatsX `sql/migrate_003_assist_action.sql` and
   `sql/migrate_004_cap_break_action.sql` to the LAN stats database, and check:

       SELECT code FROM hlstats_Actions WHERE code IN ('assist', 'cap_break');

   Two rows is ready. Without them the reports show `—` for those columns and
   the dry run says `not recorded by the stats database`; nothing fails.

## Each night

Run from `sites/lan-web` in the checkout, once the day's last match has ended.

1. **Dry run.** `python tools/build_lan_reports.py build --day 2027-07-31 --dry-run`
   lists every match it would write, the team names, and any fallback names.
   A `FAILED` line names a match it could not build; the others still build.
   A `HELD` line names a match left out and why. If the run is refused with
   `still live: <match>` and that match crashed and will never finish, run
   again with `--exclude <match>`.
2. **Build.** The same command without `--dry-run`. The day is now in staff
   preview.
3. **Staff preview.** Signed in as staff, open `/reports/` and check every
   match of the day. Each page carries a red *Staff preview* banner until the
   public can see it. Check at least:
   - both team names, and that each player is on the right team;
   - any `Player N` fallback names from step 1;
   - kills and assists look like the match staff watched (assists come from the
     match record's `assist` actions, not the live scoreboard's assist column);
   - the weapons and duels pages load and are not empty;
   - every match of the day is listed, and none from another day.
   If something is wrong, fix the cause and rebuild with `--rerun`. A rerun
   puts the day back into preview.
4. **Release.** `python tools/build_lan_reports.py release --day 2027-07-31 --by <your name>`.
5. **Day 1 only:** turn on `stats_published` from the admin page. Later days
   appear as soon as their batch is released.

`python tools/build_lan_reports.py status` lists each day's batch and whether
it is released, then every held match. `withdraw --day …` pulls a released
day back to preview.

## Held matches

`--exclude <match>` and `--include <match>` take a match id as the `HELD` and
build lines print it, may be given more than once, and are remembered: a later
`--rerun` needs neither flag again. `--include` reverses an earlier
`--exclude`, and the other way round. A dry run remembers nothing.

Staff see the held list on `/reports/` under "Held from the batch"; the
public does not. Under "Batches" staff also see each day's run: how many
reports it wrote, whether it is released, and every match it could not build
with the reason. A report whose names fell back to `Team B` or `Player N`
says so beside it, and so does one the batch could not tie to a Saturday
group game or a playoff series (it matches the two rostered teams within the
edition; the dry run prints the match it chose under each report). Two teams that
met twice, in the groups and again in the Play-in, are told apart by the clock: a
match belongs to the first of their games whose result was entered after it
started. When that does not settle it, because a result was taken back and entered
again around the match, the report is left untied and the dry run and `/reports/`
say which games it could be. Such a report is complete but lists no demos. A match held for an unfinished half stays held even when
included, because its numbers are not complete. Fixing the half in the stats
database is the only way to publish it.

## The player leaderboard

`/stats` adds up every player's numbers across the released reports of the
edition. It needs no step of its own: it reads the same rows as `/reports/`
under the same rule, so a night's numbers join the board when that night is
released, and a withdrawn night leaves it. It pools official matches only; a
match built with `--include` has a report and is left off the board. It shows
no rating: KTPR is worked out after the event.

Assists and cap breaks are read from the match record's `assist` and
`cap_break` actions (step 6 above). While no report of the edition carries
either, the board shows no column for it and says so under the table.

## What a report does not carry

No final score (the report contract records play, not the result), no damage
taken (nothing match-gated records damage received), and no timeline or
momentum. Sides per half are read off the weapons each team fired; a half
whose weapons do not clearly point one way shows `Unknown`.
