### LAN site: your next match, a phone-sized bracket, and boards that hold still (2026-12-06)

- A rostered player sees one "Your next match" block on the schedule, the playoffs page,
  their own team page and `/me`: the round, the opponent, the allotted time with its zone,
  the server and map when set, and for a captain a link to report the score (the schedule row
  or bracket box it lands on now has an anchor) and the map veto. It follows the same publish
  gates as the schedule and bracket, so it never names an unreleased pairing, and a failed
  read hides the block rather than the page.
- The live boards (schedule, playoffs, stations, veto) reload by script and wait while a field
  has focus or has been changed, so a reload no longer wipes a score being typed. Without
  scripts, a captain who owes a score gets no timed reload; everyone else keeps it.
- The playoffs page on a phone: a list of every series by round above the tree (which still
  scrolls sideways), team names linked to their team pages, labelled score boxes, bigger
  veto links, and the long "how the playoffs work" text folded into a details box.
- Team page: SUB marks, per-player check-in marks while check-in is open, the team's match
  reports and a link to its demos.

No migration. Deploy: lan-web only.
