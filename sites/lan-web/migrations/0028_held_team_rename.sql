-- A captain's rename waits for staff. Requires 0021 (team registration) first.
--
-- pending_name set means a rename is waiting; pending_tag is the tag asked for
-- with it, and NULL there is a real choice (no tag). name and tag stay what
-- the public sees until staff confirm, which copies the pair across, or reject,
-- which clears it. A captain asking again replaces the waiting request.
--
-- Single statement, so it cannot half-apply.

ALTER TABLE lan_teams
  ADD COLUMN pending_name VARCHAR(64) NULL,
  ADD COLUMN pending_tag VARCHAR(16) NULL,
  ADD COLUMN pending_name_at TIMESTAMP NULL;
