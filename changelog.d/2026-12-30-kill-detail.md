### match report: kill distance and killing-hit location per player (schema 48, 2026-12-30)

- The published report gains a top-level `kill_detail` block (contract v1.23.0). Per player it carries the
  median kill distance, a kill count per distance band, and a kill count per body group for the hit that killed.
- Distance reuses the kill-separation analyzer, which now also renders one all-weapon line per player
  (`weapon_engagement.player_profiles`).
- Hit location is new (`kill_hit_location`): the kill row holds only a headshot flag, so the killing hit is
  matched from the per-hit feed by attacker, victim, half and game clock.
- The block is in no rating, and it holds counts only: no kill position, time or victim.
- A report built before schema 48 reads `status: unavailable`. Stored reports keep their schema until they are
  regenerated.
