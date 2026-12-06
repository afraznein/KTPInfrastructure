### WSDoD staff: a run sheet on /admin, and a usable registration page (2026-12-06)

- `/admin` opens with a run sheet: registration, check-in, map-skip poll, seeds, group stage
  (round N of M), playoff bracket, placements, stats and awards release. The current step is
  marked, the counts staff steer by sit beside it (teams awaiting approval, players unpaid,
  teams not checked in, matches this round with no result or no server), and every step
  links to the page that moves it on, as do the station board, watch page and captain DMs.
- `/admin/registration`: search by team, player, Discord or SteamID; filter by awaiting
  approval, approved or unpaid; times read as "30 Jun 2027, 11:59 PM" (zoned times on the
  venue clock); registrant, approver and paid-by named where they are on a roster.
- Unapprove needs a reason. It is recorded in the staff log and sent to the captain.
- Paid is a filled badge with who and when as visible text and a confirmed undo; unpaid is
  an outline with a one-tap Mark paid.

Deploy: lan-web only, no migration. Lands after the staff phone-layout PR.
