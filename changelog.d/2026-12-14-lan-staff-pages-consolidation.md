### lan-web: fewer staff pages, regrouped sidebar (2026-12-14)

Option B of the staff-pages review, as ruled on 2026-12-14. Staff-only pages go from 15 to 12
and the sidebar from 24 links to 21 (20 for staff who are not master). No POST route changed.

- Result audit and Staff log are one **Logs** page with two tabs, *Staff changes* and *Match
  results*. `GET /admin/audit` redirects to `/admin/audit-log?view=results`, and Undo returns there.
- Photo takedown requests are handled in a staff-only block at the top of Photos (`/gallery`),
  with *Take down* and *Mark handled* beside each photo. `GET /admin/photo-requests` redirects to
  `/gallery#takedowns`; the Discord notice and the run sheet link there too.
- The SteamID check is the *Unknown to the league* tab of Player identity. Its league lookup
  runs only when that tab is open. `GET /admin/registration/steam-check` redirects to
  `/admin/identity?view=check`. This reverses the 12-09 ruling that gave it a sidebar line.
- Each team on Registration has an *Edit roster* link to `/admin/rosters#team-N`, which opens
  that team.
- Sidebar: Insights and Captain DMs move to a new *Records and checks* group with Logs; Watch
  page leaves *Public pages* and News (`/announcements`) joins it.

Nothing is deployed by this change.
