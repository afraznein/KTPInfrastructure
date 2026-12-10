### Tier 2: a real timelimit for KTPScoreTracker's Final Scores handler (2026-12-10)

- `test_score_tracker_capout.py` gains a case that lets a real `mp_timelimit`
  expire on the empty Tier 2 server and reads the plugin log in write order: the
  handler's `ST_CAPOUT_HANDLER` entry line must come before KTPMatchHandler's
  `event=PFN_CHANGELEVEL_FIRED`, with a `not_live` decision. The other three cases
  inject the Final Scores line; this one is the game DLL's own. It skips on a
  ScoreTracker older than 1.1.8 and puts the server back on dod_anzio afterwards.
