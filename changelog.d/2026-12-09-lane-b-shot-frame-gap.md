### Added
- Lane B registers KTPHLStatsX `sql/migrate_058_shot_frame_gap.sql` after 057. It adds
  `ktp_shot_events.frame_gap`: how late the server frame that ran the shot was, in microseconds
  (stats_logging 1.40.0, engine `ktp_rewind_frame_v1`). The daemon names the column in every shot
  INSERT, so Lane B cannot build that daemon ref without the migration.
- `check_shot_hitgroup_and_rewind` holds `frame_gap` NULL on every bot row, the same negative
  control as `rw_*`: the value rides the engine's rewind record, which a bot never has. The leg is
  probed on its own and skipped on a schema without the column.
