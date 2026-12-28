### LAN site: `/watch` shows group matches while they are played (2026-12-27)

`/watch` listed a group match only when its status was `live`, and nothing ever set that, so the page
showed no match for the whole group stage. A best-of-one playoff match never showed either.

- A match with a server now shows from its scheduled start until its result is in. It waits while
  either team is still playing an earlier match, and it stops showing 45 minutes past its slot if
  nobody reports it. A late match is timed from its server call or its teams' last result.
- Nothing new for staff to do. The edition needs its dates set on `/admin/terms`.
- A server number the event does not have is refused. It used to take the match off its server.
- Team names in the "You're up" messages can no longer carry a Discord link.

No migration. Deploy: lan-web.
