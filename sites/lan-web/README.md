# WSDoD LAN — web service

Dedicated FastAPI service for the LAN site: Discord login, a captain-only
seeding poll, result reporting, an auto-fed bracket, awards, uploads and the
public dossier site. Separate from the AC API, which keeps that service's
surface narrow. Voice on all player-facing copy is WSDoD **we/us/our**.

⚠️ **It serves `dodworldseries.com` at the ROOT, not `/lan/`.** *(Corrected
2026-08-14 — this said "runs behind nginx at `/lan/`", and `/lan/admin` 404s.)*
nginx has a single `location /` proxying to `127.0.0.1:8099`,
`LAN_WEB_ROOT_PATH` is empty, and the app mounts the built static site itself
(`LAN_SITE_DIR`, `LAN_SITE_AT_ROOT=1`) **after** every router — `Mount("/")`
matches every path, so a router registered later would never be reached.
🔑 That mount is why Discord OAuth, uploads and the awards API are same-origin
with the site: one host, one cookie, one redirect URI. Do not "tidy" it into a
separate vhost without re-solving all three.

⚠️ **This is no longer "Phase 0".** *(Corrected 2026-08-14 — it claimed the
poll, schedule and bracket UIs were still to come. They shipped, along with
awards, veto, stations, check-in, photos and feedback.)*

## Layout

```
app/
  main.py        FastAPI entry (+ SessionMiddleware, root_path)
  config.py      env-backed settings
  db.py          thin PyMySQL helpers (query_one/query_all/execute)
  auth.py        Discord OAuth + session_user / current_identity / require_captain
  routes/        one router per feature (app/main.py lists them). Registered
                 BEFORE the static mount, which claims "/".
  caching.py     Cache-Control: content-hashed /static links for a year, signed-out public
                 pages for 30 s, private no-store for anything with a session
  site_gate.py   serves the built site's HTML and strips the stats payload when
                 stats_published is 0 — the flag cannot hide data baked into a
                 static file, so the withholding happens on the way out
  stat_awards.py generated awards: candidates, staff nomination, master select
  admin_audit.py lan_admin_audit writer + reader
  match_stats.py per-match scoreboard, gated on stats_published
  templates/     base.html (property look: static/property.css + site.css), admin_base.html
                 (adds the staff bar; every /admin page extends it) + per-feature pages.
                 _site_header.html / _site_footer.html (+ static/chrome.css) are the one
                 header and footer on every shell: base, reg_base and the report pages.
                 The static front page carries the same labels; keep the two in step.
  registration.py  team registration rules: SteamID normalising, open/closed, invite tokens
  roster_history.py  past LAN teams + league history shown beside a registration
  free_agents.py   free-agent list reads; the public one never selects an unticked SteamID
  team_exit.py     a captain withdrawing, removing a player or handing over, a player
                   leaving; each logged
  uploads.py       spools demo and photo uploads to disk in chunks, off the event loop
                   Uploads file into the running edition only: a form naming another
                   is refused (409), and a past edition's built pages are served
                   without their upload forms. A photo is stored under the extension
                   of its detected format, not the one in its filename.
  sheet.py         the one spreadsheet-formula guard every CSV export uses
migrations/      applied in filename order by migrate.py. Awards framework is 0015-0018;
                 0020 scopes rosters by edition; 0021 adds team registration and invite
                 links; 0022 match reports; 0023 free agents; 0024 the paid flag; 0025
                 identity fixes; 0026 rules acceptance; 0027 one SteamID per edition (run
                 tools/check_duplicate_steam_ids.sql first; the key will not build over
                 duplicates); 0028 holds a captain's rename for staff; 0029 makes
                 stats_published one row per edition; 0030 Steam sign-in nonces; 0031
                 announcements; 0032 the edition record (dates, venue, map pool, server
                 count); 0033 report scope; 0034 result flags; 0035 awards_published per
                 edition; 0036 report pooling; 0037 failed DMs; 0038 gives every event
                 table its edition (DDL, so each statement commits on its own: if it
                 fails part-way, finish by hand from SHOW CREATE TABLE, do not re-run);
                 0039 report links; 0040 failed relay posts; 0041 renames the 2027 key to
                 philly-2027 (run tools/check_0041_philly_2027_key.sql first); 0042
                 staff-edited rules text.
migrate.py       idempotent migration runner (tracks applied files)
tools/lan_admin.py   CLI to seed teams/players + link Discord IDs
tools/load_match_scoreboard.py  loads the generated per-match scoreboard
tools/build_lan_reports.py  nightly match-report batch; runbook
                 docs/runbooks/LAN_MATCH_REPORTS.md
tools/seed_awards.py  creates the running edition's voted award categories from awards.json
tools/backfill_thumbs.py  thumbnails for photos uploaded before thumbnails existed
tools/check_0041_philly_2027_key.sql, tools/check_duplicate_steam_ids.sql  read-only
                 checks to run before 0041 and 0027
tools/strip_photo_exif.py  strips EXIF from gallery photos stored before uploads were
                 stripped on arrival; lists only, unless --apply. It writes a new
                 file and renames it over the old, so other hard links to a photo
                 (a FastDL copy, say) keep the GPS: check `stat -c %h` and fix those.
deploy/          systemd unit + nginx snippet
```

## Identity model (the linchpin)

`lan_players.discord_id` is what ties a Discord login to a roster. Two states,
kept distinct in `auth.py`:

- **signed in** (`session_user`) — authenticated via Discord, snowflake known
- **linked** (`current_identity`) — that snowflake matches a `lan_players` row

A user can be signed in without being linked (logged in, not yet drafted).
`is_captain` gates the poll and result reporting.

## Team registration

`/registration` lists this edition's teams, `/register` is the captain's page,
`/invite/<token>` is where an invited player signs in and accepts, and
`/admin/registration` is where staff approve, re-send or remove invites, and
export a CSV (it carries each confirmed player's paid flag and when it was set,
and nothing else about payment). Everything is scoped to `LAN_EDITION`.

- Off until `LAN_REGISTRATION=1`, so a deploy cannot open sign-ups on a past
  edition. `LAN_REGISTRATION_CLOSES` (ISO 8601 with an offset) closes it; unset
  is open, and an unreadable value counts as closed. `LAN_ROSTER_MAX` (default
  10, subs included), `LAN_TEAM_CAP` and `LAN_ENTRY_FEE` are the other terms.
  A term staff have set on `/admin/terms` wins over its environment value (see
  below), so the env file alone does not say whether registration is open or
  what the roster max is. Read `/admin/terms` for the terms in force.
- Rosters lock on their own time, not at close: the edition record's roster lock,
  else `LAN_ROSTER_LOCK_AT`, else the event's first day. New teams stop at the first
  day. `LAN_MIN_ROSTER` (default 6) is what a team needs to be seeded and drawn;
  `/teams`, the team page, the captain's page and `/admin/registration` mark a
  smaller one "short (k of N)". Staff adding a player on `/admin` can mark them a
  substitute.
- `LAN_TIMEZONE` (an IANA name such as `America/New_York`) sets the zone for page
  footers and staff Discord posts, with its own abbreviation and daylight saving.
  Unset, or a name the system does not know, keeps the fixed UTC-4 "EDT" stamp.
- `LAN_PAYMENT_INFO` is how to pay, shown beside each player's own paid mark on
  `/me` and the roster. Unset reads "Payment details to come." A captain sees every
  player's paid mark on their roster; a player sees only their own.
- Those environment values are the defaults. Master staff set the terms in force
  (open or closed, close date, roster max, team cap, seats, fee) on `/admin/terms`,
  stored per edition in `lan_settings` as `terms:<edition>:<name>`; an emptied
  value falls back to the environment's. The same page keeps the edition record
  (`lan_editions`: name, dates, venue, time zone, map pool, server count, roster
  lock); its name and time zone override `LAN_EDITION_NAME` and `LAN_TIMEZONE`.
  Every change is in the staff action log. If the stored terms cannot be read,
  registration counts as closed.
- A registered team is public only once staff approve it; renaming it sends it
  back. Teams staff add by hand are public as before.
- Invite links are single-use, bound to one team, and dead once registration
  closes. Only the token's hash is stored, so a link is shown once; "new link"
  mints another and kills the old one. Once rosters close staff are offered no
  new link either, since accepting one is refused.
- Only a master grants or revokes staff access; every grant and revoke is in the
  staff action log.
- Staff may add a player past the roster max. The add form warns first, the
  result line says "N of M", and the staff log row notes it.
- SteamIDs are validated and stored as `STEAM_0:Y:Z`, ported from keep-the-prac's
  `normalizeTypedSteamId`.
- A captain creating a team and a player accepting an invite prove their SteamID
  by signing in through Steam (OpenID 2.0, no API key): `/steam/start` sends the
  browser to Steam and `/steam/callback` checks the assertion against the flow
  that asked, has Steam confirm it (`check_authentication`), refuses a repeated
  `openid.*` parameter, and spends the response nonce in
  `lan_steam_openid_nonces` (migration 0030). The proven id rides the session
  for half an hour, bound to the Discord account; nothing typed on those two
  forms is read. `lan_players.steam_verified_at` is set on such rows and NULL
  on a SteamID a person typed (staff add, staff re-bind). A free-agent listing
  (`/free-agents/me`) needs the same proof, keeps `lan_free_agents.steam_verified_at`,
  and placement copies the mark onto the roster row; an edit with no fresh sign-in
  keeps an already proven id and never reads a typed one.
  The callback address is derived from `DISCORD_REDIRECT_URI` when that ends in
  `/auth/callback`, otherwise from the request. The service must be able to
  reach `steamcommunity.com` over HTTPS.
- The "Unknown to the league" tab of Player identity (`/admin/identity?view=check`;
  the old `/admin/registration/steam-check` redirects there) lists rostered players
  whose SteamID the league has no record of (the same `player-history` call), with whether each
  id was proven or typed and any earlier LAN teams. A league that cannot be read
  shows those players as not checked, never as known.
- Creating a team and accepting an invite both need a ticked box accepting the
  event rules, code of conduct, venue policy and photo notice, beside a short
  note on what is stored. The time goes in `lan_players.accepted_rules_at`
  (migration 0026). A player with no time (registered before the box, or added
  by staff) is asked once on `/register`. A rules change is a news post, not a
  new acceptance.
- `/registration` and the staff page count seats: confirmed players (accepted
  invites, subs included; waiting invites do not count) against `LAN_SEATS`
  (default 90; the seat total on `/admin/terms` wins). Nothing is refused when it fills.
- Staff get a post in `LAN_REGISTRATION_ALERT_CHANNEL_ID` (default: the feedback
  channel) through the relay when a team registers. Approve and un-approve DM the
  captain through `notify_captains`, which does nothing until
  `LAN_DISCORD_BOT_TOKEN` is set; meanwhile `/register` shows the status.
- Every staff page carries a banner while `LAN_DISCORD_BOT_TOKEN` is unset.
  Once it is set, `/admin/captain-dms` lists captains the bot shares no Discord
  server with (their DMs fail silently). It reads guild membership only, never
  opens a DM, caches for five minutes and refreshes at most once a minute.
- The captain's page shows each player's past LAN teams (from `ktp_lan`, other
  editions) and league roster history from ktpleague.gg's
  `/api/internal/lan/player-history`, matched on the SteamID64. Set
  `LAN_LEAGUE_HISTORY_URL` and `LAN_LEAGUE_HISTORY_SECRET` (equal to the site's
  `INTERNAL_LAN_SECRET`). No database credential for the league lives here. If
  the league cannot be read the page says so and registration carries on.
- While registration is open, a captain can remove a player, hand the captaincy
  to a rostered player with a Discord login, or withdraw the team by typing its name; a player
  can leave, but a captain must hand over or withdraw first. Withdrawing deletes
  the team, its roster and invites, as staff's team delete does, and is refused
  once the team is seeded or in the schedule or bracket. Each action writes a row
  to the staff action log, and a removed row's paid mark is copied into it.
- Once `LAN_REGISTRATION` is on, the event pages' nav carries Registration and
  Free agents, and the registration pages' nav carries Event pages. Match reports
  (`/reports/`) are in the event nav and linked from the schedule and bracket.
- `/team/<id>` for a team awaiting approval opens for its own players and for
  staff, marked as awaiting approval; everyone else still gets a 404.

### Free agents

`/free-agents` is the public list, `/free-agents/me` is a signed-in player's own
listing, and `/admin/free-agents` is where staff place a free agent on a team or
remove a listing. Same edition scope and the same `LAN_REGISTRATION` switch.

- Public by operator ruling: alias, class or role, experience, availability and
  notes. The SteamID is collected for staff and shown only if the player ticks
  to include it. The form says beside the notes field that it is all public.
- The Discord handle is shown only to staff and to captains of teams in this
  edition, and is selected only for them. The form says so. A new listing posts
  a staff alert; placement DMs the player and the team's captain (dormant until
  the bot token is set, as above).
- Withdrawing works even after registration closes.
- Placement seats the player directly as a confirmed roster row (no invite: they
  already gave their alias and SteamID) and deletes the listing in one
  transaction, recorded in the staff action log. It respects `LAN_ROSTER_MAX`,
  counting pending invites. Anyone who joins a roster by invite drops off the list.
- The player's own listing page and the staff view show the same roster history
  as the captain's page. The public list does not, and never asks the league.

## Weekend format

`app/event_format.py` keeps each edition's starting format as data, keyed by
edition: the number of group rounds, the slot length, which rounds play the day
before the group day, each day's first start, unofficial timetable blocks (the
Friday draft tournament) and whether the Play-in moves to the group day's
evening as a series. Days are offsets from the group day, so moving the
edition's dates moves the whole weekend. An edition with no entry runs the
single-day 2026 shape.

Staff change it on `/schedule` (staff only): the round count, slot length and
each day's first start (`lan_settings` row `event_format:<edition>`); the day
and start of any one round at that round; the draw on Seeds. The round count is
locked once group matches are generated. A per-round day pick is stored as its
weekday and its offset from the group day (an older pick may be a bare offset or
an ISO date). When the edition's dates move, the pick keeps its weekday while the
event still has that day, then its offset; a pick that lands on no event day plays
on the format's day, and `/schedule` tells staff which rounds to set again.
The timetable, team pages and calendars go by the date a match starts on: a start
before 6 AM belongs to the evening before, so a Friday round moved to 12:30 AM is
listed under Saturday and stays a Friday round in the staff picker. The 2027 entry starts at seven rounds of 75 minutes, two on Friday
evening, the Play-in best of three on Saturday night, and the Fairest
seven-round draw. At six rounds the default is the Fairest six-round draw.

## Local dev

```bash
python -m venv venv && . venv/bin/activate     # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                            # fill LAN_WEB_SECRET_KEY + DB creds

# create the DB + user (see .env.example header), then:
python migrate.py
uvicorn app.main:app --reload --port 8099
```

`/health` works with no Discord app configured (it needs the database: it answers 503
without one, and names the newest applied migration with one). To exercise the OAuth →
identity path before real rosters exist, register a dev Discord app (redirect
`http://127.0.0.1:8099/auth/callback`), then link your own Discord ID:

```bash
python tools/lan_admin.py add-team   --name "Test Team" --tag TT
python tools/lan_admin.py add-player  --team "Test Team" --display you \
      --discord <your-discord-id> --discord-name you --captain
```

## Deploy (prod)

1. Point the LAN domain at the box (A-record) + Let's Encrypt cert.
2. Register the Discord app; redirect `https://YOUR_DOMAIN/auth/callback`.
3. `/opt/lan-web` ← this dir + a venv with `requirements.txt` (Pillow included:
   photo uploads are refused without it); secrets in `/etc/ktp/lan-web.env`
   (`LAN_WEB_ENV=prod`, `LAN_WEB_ROOT_PATH` empty, Discord creds, DB creds).
4. Apply the schema as the service, with its environment (see *Running migrate.py on the box*).
5. Install `deploy/lan-web.service`; add `deploy/nginx-lan.conf.example` to the
   TLS server block; reload nginx. The unit runs uvicorn with `--no-access-log`: nginx
   already logs every request, and uvicorn's copy put invite links and Steam sign-in
   returns in the journal, which is kept far longer than nginx's logs.

### Updating a running box

`provision/deploy-lan-web.sh` (run from WSL or the data server; it needs rsync, ssh and python3).
It ships `app/`, `tools/`, `migrations/` and `migrate.py` to `/opt/lan-web`, each directory into
its own directory there with `--delete`, so `data/` (uploads), `venv/` and the env file beside
them are never touched. With no flag it is a dry run.

Before it changes anything it runs `scripts/ktp-lan-web-drift.py` over the same four paths and
refuses if any of them holds a file that exists only on the box (a `--delete` would destroy it),
refuses a source tree that is not the reviewed one, and refuses while a migration in this
checkout is not recorded on the box. Shipping a migration file does not apply it, so a release
that carries a new migration is three steps:

1. `./provision/deploy-lan-web.sh --migrations-only --apply` ships `migrations/` and `migrate.py`
   only. Nothing is restarted and nothing is applied.
2. On the box, apply them as the service (see below).
3. `./provision/deploy-lan-web.sh --apply` ships everything, restarts the service and re-checks.

Its last step records what it shipped in the box's deploy manifest: a row for each file whose last
row is not already these bytes, and a tombstone for each recorded file it deleted. If that fails it
prints a warning and the deploy still counts as good; the next one tries again. It needs a
`ktp-install` on the box that has `--record-removed`. A deploy with `--force-unreviewed-source`
records nothing and says so.

### Running migrate.py on the box

`app.config` reads its settings from the environment only, and the database credentials
live in `/etc/ktp/lan-web.env` (root, mode 600). A bare `python migrate.py` from a root shell
therefore runs against the development defaults, not the live database. Run it the way the
service runs, so no credential is copied or sourced into a shell:

```bash
systemd-run --quiet --wait --pipe --collect \
  -p EnvironmentFile=/etc/ktp/lan-web.env -p User=lanweb -p WorkingDirectory=/opt/lan-web \
  /opt/lan-web/venv/bin/python migrate.py
```

`scripts/ktp-lan-web-migrations.py` reads `lan_schema_migrations` the same way.

### Host pieces outside the app deploy

`deploy-lan-web.sh` ships the app only. These are installed with `ktp-install` from
`/opt/ktp-infra` (see `docs/DEPLOY_MANIFEST.md`), so each one gets a manifest row:

| on the box | from this repo |
|---|---|
| `/etc/systemd/system/lan-web.service` | `sites/lan-web/deploy/lan-web.service` |
| `/etc/systemd/system/lan-web.service.d/10-after-time-sync.conf` | `scripts/systemd/dropins/lan-web.service.d/10-after-time-sync.conf` |
| `/etc/nginx/conf.d/ktp-gzip-text.conf` (every site on the box) | `ops/data-server/nginx/conf.d/ktp-gzip-text.conf` |
| `/usr/local/bin/ktp-data-server-health.sh` (pages when `/health` fails) | `scripts/ktp-data-server-health.sh` |

The vhost `/etc/nginx/sites-enabled/lan-web` is the exception: certbot writes its TLS lines in
place, so it cannot equal a file here. `deploy/nginx-lan.conf.example` is its shape, and
`docs/LIVE_SCRIPT_INVENTORY.md` records how the live file differs.

A file reported as box-only is either something to commit or something to remove on purpose; a
deploy refuses until it is one or the other. Read the list before forcing anything.

Deploy from a Linux checkout or with CR stripped. A Windows-side copy lands as CRLF and every file then
looks behind `main` when it is not; `docs/LIVE_SCRIPT_INVENTORY.md` has the comparison that tells the two apart.

### Privacy takedowns and the offsite copy

Uploaded photos and demos are copied offsite every night by `scripts/ktp-lan-offsite.sh`, and that
copy never deletes. When staff take a photo or demo down **for privacy**, it must also be removed
from the offsite copy (operator ruling 2026-12-17). Take it down on the site first, then on the data
server run `ktp-lan-offsite.sh --purge photos/<stored name>` (or `demos/<id, 6 digits>.zip`), first as
a dry run and then with `--commit`. The stored name comes from `lan_admin_audit`. The exact steps and
checks are in `docs/BACKUP_SCOPE.md` §1.3, *Privacy takedown*. A takedown for any other reason
leaves the offsite copy alone.

## Blocked on (external prerequisites)

- **Domain + TLS** — Discord OAuth needs an HTTPS redirect; no bare-IP http.
- **Discord application** — client id/secret/redirect.
- **Drafted rosters** — populate `lan_players` (the poll can't open until then).
