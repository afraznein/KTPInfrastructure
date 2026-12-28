### mmr: momentum parameters refit on the season, and the fetch reads the corpus it documents (2026-12-28)

- `scripts/mmr/momentum_params.json` is refit for the first time since week 1: 1,885 halves (264
  official) against 174 (18), 3,833 capouts against 180. Seven maps now price objectives from a
  scoreboard fit (R² 0.88 to 0.997 on 12 to 80 team-halves each) where only `dod_thunder2` did;
  three are rejected by the condition-number gate and stay on the fallback. Thirteen of seventeen
  maps have their own lift curves. `rho` moves 0.324 -> 0.251, the pooled cap half-life 6.5 s ->
  4.0 s and the pooled capout half-life 15.2 s -> 8.8 s. Momentum is still research and not a
  KTPR component, so no rating moves; the published methodology picks the values up on the next
  weekly run.
- `momentum_fetch.py` selected `match_type IN (0,1)` and called it officials plus 12mans.
  Type 1 is scrims; 12mans are type 2. It now selects `(0,2)`, the corpus the docs describe.
- The fetch pulls the demo team-score labels from `ktp_team_score_observations` and
  `momentum_report.py` fits scoring on them, so a refit no longer needs a backfill SQL file from
  another repository (`--labels` still reads one). 129 official matches are labelled there.
- Each fetch query carries `MAX_EXECUTION_TIME`, because a client that gives up does not stop the
  server's query and a long read on the MyISAM frag table holds up the daemon. Output is decoded
  as UTF-8 on every platform; on Windows the fetch failed on the first non-cp1252 player name.
