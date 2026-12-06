-- What the nightly batch knows about each report beyond the report itself.
--
-- schedule_id / bracket_id: the Saturday group game or the playoff series this
-- match was, as the batch matched it by the two rostered teams within the
-- report's edition. At most one is set; both NULL means the batch could not
-- tell (an unrostered side, or the pair met in more than one game it could not
-- tell apart). A redraw that deletes the row clears the link rather than
-- leaving it pointing at a different game.
--
-- fallback_names: which names the report had to replace with a generic label
-- ("team_b", "player 3"), so staff can see them on /reports/ without the dry
-- run's output. Never sent to the public.
--
-- lan_report_batches.failed already holds JSON; the batch now writes
-- [{"match_key", "reason"}] objects there instead of bare keys, and readers
-- take either shape, so it needs no change here.
ALTER TABLE lan_match_reports
  ADD COLUMN schedule_id    INT UNSIGNED NULL,
  ADD COLUMN bracket_id     INT UNSIGNED NULL,
  ADD COLUMN fallback_names JSON         NULL,
  ADD CONSTRAINT fk_lan_match_reports_schedule FOREIGN KEY (schedule_id)
    REFERENCES lan_schedule (id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_lan_match_reports_bracket FOREIGN KEY (bracket_id)
    REFERENCES lan_bracket (id) ON DELETE SET NULL;
