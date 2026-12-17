### LAN site log: invite tokens masked; staff counted only from served staff pages (2026-12-14)

- `sites/lan-web/deploy/nginx-lan.conf.example` and the new `nginx-lan-invite-mask.patch` (against
  the live vhost at md5 `f9be72d9`): a `map $uri $lanweb_log_uri` logs any `/invite/<token>` path as
  `/invite/<redacted>`, keeping anything after the token. The rest of the `lanweb_insights` line is
  unchanged. Operator ruling Q8 (a), 2026-12-14.
- `scripts/lan-log-mask-invites.py`: one-off cleanup of the tokens already on disk, in the site's own
  log (`--format lanweb`) and in nginx's default combined log, which held the site's requests and
  referrers before 2026-12-12 (`--format combined`). Counts only without `--apply`; with it, backs up
  each file it changes with `cp -a`, keeps owner, mode and (for rotations) times, and refuses until
  `nginx -T` shows the masking format.
- `scripts/ktp-lan-traffic.py`: a visitor is staff only when served a staff page (GET/HEAD 200 or 304,
  or POST 303 under `/admin`). Scanner 404s on `/admin/.env`, the signed-out 303 to `/login`, a 403
  and nginx's www 301 no longer count as staff or drop the client from the day. Ruling Q9 (a).
- Tests: `tests/unit/test_lan_log_mask_invites.py` (new) and `tests/unit/test_lan_traffic.py`.
  Nothing is installed by this change.
