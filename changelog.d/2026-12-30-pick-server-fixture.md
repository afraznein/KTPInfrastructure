### weekly outliers: `--pick-fixture` ranks servers for a scheduled fixture (2026-12-30)

- `scripts/weekly_outliers.py --pick-fixture MATCH_ID` asks the `--pick-server` question for a website
  fixture before it is played. It reads the two registered rosters of that match from the website's public
  tables, maps each current Steam link to its game-server player, and ranks the servers by those players'
  own measured ping, worst player first.
- Players are named by league alias. A rostered player with no current Steam link, or with no history on
  the game servers, is named on stderr and left out of the ranking. Members who left a roster are not on it.
- It needs `KTP_SUPABASE_URL` and `KTP_SUPABASE_SECRET_KEY` (or the publishable key) in the environment,
  the same pair the report service reads. The weekly timer run does not use the option and is unchanged.
- `--pick-server` by name list is unchanged; both share one ranking printer.
