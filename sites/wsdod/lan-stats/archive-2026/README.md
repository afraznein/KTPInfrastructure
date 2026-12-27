# Finished 2026 scripts

One-off scripts from the Philly 2026 LAN, kept as the record of what was done; no build or deploy uses them. `insert_captures.py` and `insert_captures_lanbox.py` wrote the recovered capture events to the two stats databases, and `lanbox-captures-recovery.sql` is the exact SQL the second one ran. `seed_award_selections.py`, `swap_tourist_award.py` and `embed_damage.py` were one-time fixes to the awards and the page data. Do not run them again: the insert scripts delete and rewrite every capture row in their target.
