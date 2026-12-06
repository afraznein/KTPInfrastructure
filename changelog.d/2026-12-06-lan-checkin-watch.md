### lan-web: staff check-in for a player, and the watch page shows what is live (2026-12-06)

- Check-in (G16): staff can check a player in on their behalf, for a dead phone or a player with
  no Discord login, or take them back off. `/checkin` shows staff one button per rostered
  player. It works whether or not the desk is open, keeps the first check-in time, and logs
  `checkin_staff` / `checkin_staff_undo` in the staff action log in the same transaction.
- Watch (G12): `/watch` lists one feed per game server in the edition record (server N relays
  on port 28020 + N - 1), and still lists the LAN box's five while no count is recorded. The
  page and `/watch/servers.json` share one list, so they no longer disagree.
- Watch (DW-19): each feed shows the match live on that server, with the round or bracket
  label, the map, the score and links to both team pages. It reads the group schedule and the
  bracket and shows nothing until staff publish them (staff see it on the page before). The card
  refreshes with the 15-second status poll; `/watch/servers.json` reads the database and the HUD
  backend once per five seconds, whoever is watching.

Deploy: lan-web only, no migration. A server count above five needs matching frp relay ports
(28025 and up) on the data server before those feeds can be watched.
