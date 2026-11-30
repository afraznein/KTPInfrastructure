-- Rules acknowledgement: when each player accepted the event rules, code of
-- conduct, venue policy and photo notice. Requires 0021 (team registration) first.
--
-- Set at team creation and at invite acceptance, which both now require the box.
-- NULL means the player has not accepted: everyone registered before this
-- column existed, and anyone staff added or placed. Those players are asked once
-- on their team page, and the first acceptance is kept. A change to the rules is
-- announced in a news post and does not clear it.
--
-- Single statement, so it cannot half-apply.

ALTER TABLE lan_players
  ADD COLUMN accepted_rules_at TIMESTAMP NULL;
