### LAN site: match reports for two teams that meet twice in a day (2026-12-27)

The 2027 Play-in is on the group day's evening, so a pair can play twice in one day. The nightly batch
could not choose between the two games, so it tied neither report to a game and both lost their demos.

- `build_lan_reports.py` uses each match's start: it belongs to the first of the pair's games whose
  result was entered after it started. The two databases' clocks are compared, so they may differ.
- When a result was taken back and entered again around the match, the report is still built and left
  untied. The dry run and staff's `/reports/` say which games it could be.
- `docs/runbooks/LAN_MATCH_REPORTS.md`: a match belongs to the day it started on, so a map that starts
  after midnight is in the next day's batch.

No migration. Deploy: lan-web (the batch ships with it).
