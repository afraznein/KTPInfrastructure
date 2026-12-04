### `lan-web`: staff see a live league suspension when approving a team (2026-12-03)

`/admin/registration` now shows, under each confirmed player, the roster-history line the captain
page already had (earlier LAN teams and league stints) and a league suspension line. The same
line is on `/admin/free-agents`. It reads the `leagueSuspension` field that ktpleague.gg's
player-history route returns: `SUSPENDED IN THE LEAGUE`, marked `current` or `historical record
(from before the league site)`, with the end date when there is one.

It is a flag for staff and blocks nothing: a suspended player can still register and the team can
still be approved. Players and captains are never shown it. A league build that does not send the
field, a field in any other shape, or a failed read all show as `unknown`, never as clear. No
reason text is read or kept.

No migration. Until the league-side change is deployed every player reads `unknown`.
