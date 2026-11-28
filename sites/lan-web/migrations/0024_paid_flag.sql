-- Entry-fee paid flag: staff mark each confirmed player paid or unpaid. Requires
-- 0021 (team registration) first: "confirmed" reads lan_players.invite_id and
-- lan_invites.accepted_at, which 0021 adds.
--
-- A flag, not a ledger. Registration takes no money, so there is no amount, no
-- method and no card or account detail here, and there must never be. paid_at
-- set means paid; paid_by is the staff member who set it. Unmarking clears both.
-- The full history of who flipped it and when is in lan_admin_audit
-- (player_paid / player_unpaid), written in the same transaction as the change.
--
-- Single statement, so it cannot half-apply.

ALTER TABLE lan_players
  ADD COLUMN paid_at TIMESTAMP NULL,
  ADD COLUMN paid_by BIGINT UNSIGNED NULL;
