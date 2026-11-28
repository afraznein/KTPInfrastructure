### `analytics`: public report contract 1.3.0 adds optional weapons and duels (2026-11-28)

`scripts/build_public_report_v1.py` accepts optional `weapons` and `duels` lists in its
analytics input and publishes them as `weapons[]` (per player and weapon: kills,
headshots, damage, shots, hits, accuracy, hit groups) and `duels[]` (killer/victim
pairings with kills, headshots and a derived `cross_team`). A bundle carrying either
section moves all three documents to contract `1.3.0` and validates against the new
`schemas/1.3.0/` set; a bundle without them is byte-identical to `1.2.0`, so the existing
goldens and negative inventory are untouched. Rows carry display names and team keys
only and pass through the same privacy guard. The LAN site's 2027 match reports are the
first producer.
