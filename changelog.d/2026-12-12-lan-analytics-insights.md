### lan-web: staff insights page, stalled registrations, Discord source tags (2026-12-12)

- New `/admin/insights` (staff only, linked from the sidebar under People): teams waiting for
  approval and for how long, invites nobody answered with their age, teams under the seeding
  minimum, the registration funnel step by step, and daily traffic from the nightly count file
  (`LAN_INSIGHTS_FILE`, default `/var/lib/lan-web/insights/daily.jsonl`). No script; the
  sparkline is server-side SVG.
- The run sheet's *Needs you now* now gives the oldest waiting team's age, invites unanswered for
  over a week, and teams under the minimum, until the event starts. Nobody is messaged.
- Links the site posts to Discord for players (captain DMs, vote openings, the announcement
  cross-post) carry `?src=discord`. A tagged GET is redirected to the same URL without the tag,
  so a copied address does not carry it. Staff-alert links to `/admin` are not tagged.

### scripts: ktp-lan-traffic nightly count (2026-12-12)

- `scripts/ktp-lan-traffic.py` reads the site's own nginx log and its rotations and writes one
  JSON line per day: visitors, page views per first path segment, `src` tags, referrer kind,
  phone vs desktop, 404s and server errors. No address, user agent, query string or deeper path
  is written; anyone who opened `/admin` that day is left out entirely. Tests:
  `tests/unit/test_lan_traffic.py`.
- `scripts/systemd/ktp-lan-traffic.{service,timer}`: daily at 00:20, after logrotate. Not
  installed or enabled.
- `sites/lan-web/deploy/nginx-lan-access-log.patch`: the exact change to the live vhost that gives
  the site its own log in the `lanweb_insights` format, mirrored in `nginx-lan.conf.example`.
  Not applied.
