### docs: a plan for lan-web's two per-match stat stores (2026-12-07)

- New `docs/runbooks/LAN_MATCH_STAT_STORES.md`: the 2026 scoreboard (`lan_match_scoreboard`,
  `/api/stats/match/{key}`) and the 2027 match reports (`lan_match_reports`, `/reports/`) side by side,
  where their assists disagree (HUD counter against the match record), and the order to freeze the
  scoreboard at 2026 without touching the published 2026 figures. No code change.
