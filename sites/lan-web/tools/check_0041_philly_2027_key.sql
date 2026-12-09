-- READ-ONLY. Run before and after migrations/0041: rows on the old 2027 key and on
-- the new one, per table. After it, old_key is 0 on every row and new_key carries
-- what old_key held before. The 'rows examined' line is the positive control.

SELECT 'rows examined' AS tbl,
       NULL AS old_key,
       (SELECT COUNT(*) FROM lan_teams) + (SELECT COUNT(*) FROM lan_players)
         + (SELECT COUNT(*) FROM lan_settings) AS new_key
UNION ALL SELECT 'lan_editions',
  (SELECT COUNT(*) FROM lan_editions WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_editions WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_settings',
  (SELECT COUNT(*) FROM lan_settings WHERE k LIKE '%:denver-2027' OR k LIKE '%:denver-2027:%'),
  (SELECT COUNT(*) FROM lan_settings WHERE k LIKE '%:philly-2027' OR k LIKE '%:philly-2027:%')
UNION ALL SELECT 'lan_teams',
  (SELECT COUNT(*) FROM lan_teams WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_teams WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_players',
  (SELECT COUNT(*) FROM lan_players WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_players WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_invites',
  (SELECT COUNT(*) FROM lan_invites WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_invites WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_player_aliases',
  (SELECT COUNT(*) FROM lan_player_aliases WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_player_aliases WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_free_agents',
  (SELECT COUNT(*) FROM lan_free_agents WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_free_agents WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_report_batches',
  (SELECT COUNT(*) FROM lan_report_batches WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_report_batches WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_match_reports',
  (SELECT COUNT(*) FROM lan_match_reports WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_match_reports WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_announcements',
  (SELECT COUNT(*) FROM lan_announcements WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_announcements WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_award_candidates',
  (SELECT COUNT(*) FROM lan_award_candidates WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_award_candidates WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_award_selections',
  (SELECT COUNT(*) FROM lan_award_selections WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_award_selections WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_award_staff_votes',
  (SELECT COUNT(*) FROM lan_award_staff_votes WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_award_staff_votes WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_awards',
  (SELECT COUNT(*) FROM lan_awards WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_awards WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_bracket',
  (SELECT COUNT(*) FROM lan_bracket WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_bracket WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_demos',
  (SELECT COUNT(*) FROM lan_demos WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_demos WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_matches',
  (SELECT COUNT(*) FROM lan_matches WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_matches WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_photos',
  (SELECT COUNT(*) FROM lan_photos WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_photos WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_report_scope',
  (SELECT COUNT(*) FROM lan_report_scope WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_report_scope WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_result_audit',
  (SELECT COUNT(*) FROM lan_result_audit WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_result_audit WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_result_flags',
  (SELECT COUNT(*) FROM lan_result_flags WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_result_flags WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_schedule',
  (SELECT COUNT(*) FROM lan_schedule WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_schedule WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_stations',
  (SELECT COUNT(*) FROM lan_stations WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_stations WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_streams',
  (SELECT COUNT(*) FROM lan_streams WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_streams WHERE edition = 'philly-2027')
UNION ALL SELECT 'lan_veto',
  (SELECT COUNT(*) FROM lan_veto WHERE edition = 'denver-2027'),
  (SELECT COUNT(*) FROM lan_veto WHERE edition = 'philly-2027')
UNION ALL SELECT 'edition columns not covered',
  NULL,
  (SELECT COUNT(*) FROM information_schema.columns
   WHERE table_schema = DATABASE() AND column_name = 'edition'
     AND table_name NOT IN ('lan_editions', 'lan_teams', 'lan_players', 'lan_invites',
       'lan_player_aliases', 'lan_free_agents', 'lan_report_batches', 'lan_match_reports',
       'lan_announcements', 'lan_award_candidates', 'lan_award_selections',
       'lan_award_staff_votes', 'lan_awards', 'lan_bracket', 'lan_demos', 'lan_matches',
       'lan_photos', 'lan_report_scope', 'lan_result_audit', 'lan_result_flags',
       'lan_schedule', 'lan_stations', 'lan_streams', 'lan_veto'));
