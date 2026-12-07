### lan-web: a relay or webhook post that fails is recorded, like a refused DM (2026-12-06)

- `migrations/0040_post_failures.sql`: `lan_post_failures` (route, channel, Discord's code and message,
  the start of the message, when).
- `app/notify.py`: `post_relay` (staff alerts, photo-removal requests, feedback) and `post_announcement`
  (the webhook) record a send that was tried and failed. Both still return a bool and never raise; a
  post that was never tried because the relay, webhook or channel is unset is not a failure.
- `/admin/captain-dms`: a "Channel posts that failed (last 48 hours)" table under the refused DMs,
  shown whether or not captain DMs are on.
