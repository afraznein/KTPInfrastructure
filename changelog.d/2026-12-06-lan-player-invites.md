### LAN site: invite tools for captains (2026-12-06)

- A new invite link on `/register` has a Copy link button, and a Share button where the
  browser offers the native share sheet. Without the clipboard API the link is selected for a
  manual copy.
- Each waiting invite says how long ago its link was made, read off the database clock.
- The captain gets a Discord DM when a player accepts an invite or leaves the roster, through
  the same `notify_captains` path as approval and placement (a no-op without the bot token).
- `/free-agents` shows a captain with a free roster place an Invite to my team button on each
  card. It makes an invite named for the listing, carries the SteamID only if the player chose
  to show it, and shows the link on `/register` for the captain to send. Nothing is sent to the
  player from the site. Discord handles stay visible to approved teams' captains only.
  The button and the route follow the roster window (open until rosters lock), not
  registration, the same as `/register/invite`.
- The registration pages link the KTP AntiCheat client download and setup guide on
  ktpleague.gg (rule 3.3).

No migration. Deploy: lan-web only.
