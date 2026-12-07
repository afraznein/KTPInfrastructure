### lan-web: /watch names the match on the main stream and lists the newest match reports; check-in and schedule labels (2026-12-07)

- `/watch`: a line above the stream names the match it carries (round or series, map, server, both teams
  linked, live score), refreshed by the 15 s poll. Staff pin the server on `/stations` (Caster / streams,
  logged in the staff action log, kept per edition as `featured_server:<edition>`); unpinned, or while
  nothing is live on the pinned server, it is the furthest-along live playoff match, else the only live
  match, else nothing. `/watch/servers.json` gains `featured` and each server's number.
- `/watch` lists this edition's newest match reports the viewer may see (same rule as `/reports/`), or
  says when they post.
- `checkin.html` and `schedule.html`: column headers are `<th scope="col">`; the round-map box, the
  server picker and the hidden draft-pool copy area have names. A scan test holds both pages to it.
