### LAN site: /me is the player's status page; paid marks for captains (2026-12-06)

- `/me` for a rostered player links their team page and says whether staff approved it,
  shows their role (captain, player or substitute), the SteamID on file and how it was set,
  their own paid mark with the payment note, check-in state, and a Manage registration button
  (roster, invites, leaving or hand-over). A one-time rules acceptance still owed shows first.
- A signed-in free agent with no team sees their listing on `/me`, with the edit link.
- G20: the captain's roster on `/register` shows paid or unpaid for each player; a player
  sees only their own mark there and on `/me`.
- New setting `LAN_PAYMENT_INFO`: how to pay, shown beside the player's own mark. Unset reads
  "Payment details to come." The site still takes no payment and stores no payment detail.

No migration. Deploy: lan-web only; set `LAN_PAYMENT_INFO` when the payment method is ruled.
