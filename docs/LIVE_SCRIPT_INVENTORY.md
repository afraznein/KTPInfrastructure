# Live script inventory — 2026-09-11

A snapshot, not a record: it was measured once, read-only, and goes stale the next time anything is
installed. `docs/DEPLOY_MANIFEST.md` is how installs get recorded from now on; this is the baseline that
existed before the manifest did.

**Update 2026-09-13.** The files marked UNTRACKED on 2026-09-11 are now in this repo, byte-identical to the
installed copies (re-hashed read-only that day), so their rows below read MATCH. `/etc/rc.local` on Atlanta and
Dallas was missing from the first pass; it is added below. Those two hosts start it through the distro unit
`/usr/lib/systemd/system/rc-local.service`, while Denver, New York and Chicago have an `/etc/systemd/system`
copy written by `provision-gameserver.sh`. None of these files is in a deploy manifest yet.

**Method.** On each host, every file reachable from a systemd unit's `Exec*=`, a cron entry, `/usr/local/{bin,sbin}`,
`dodserver`'s crontab or a running app's `/opt/<app>` tree was hashed. Each md5 was then looked up against every
historical blob of every same-named file in every KTP repo, and, where names differ, by git blob id. Controls on every
host: a known file hashed, and a nonexistent path reported missing.

⚠️ **That by-name lookup is the step to be careful with: resolve a live script to its source by PATH,
never by basename.** Three directories here carry the same stems with different roles — `scripts/`
the executable, `scripts/cron.d/` the cron file, `scripts/systemd/` the unit — so a basename match
has reported DRIFT for a host that was correct. Read `source_path` off the deploy manifest row, or
derive the candidates and require exactly one; see `docs/runbooks/LIVE_HOST_PROBE_TRAPS.md`.

**Strip CR before calling a file behind.** An md5 of a CRLF copy never equals the LF blob, so a file
deployed from a Windows checkout reads as DRIFT with the same text. `/opt/lan-web` once showed 31 files
"drifted" from `main` and every one was a CRLF-only difference from an old Windows-side deploy. Compare with
`tr -d '\r' < <file> | md5sum` against the blob, or `git hash-object --path=<repo path> <file>` inside a
checkout, which applies the repo's `eol=lf`. Plain `git hash-object` is not a neutral check: Windows
`core.autocrlf=true` strips CR and a Linux box does not.

| verdict | meaning |
|---|---|
| MATCH | byte-identical to a blob; the commit shown holds it |
| TEMPLATED | a filled `.example`; the commit is the template's last change before the file's mtime (inferred, not recorded) |
| GENERATED | written by an installer script, so no blob can equal it |
| DRIFT | a same-named source exists but no version of it has these bytes |
| UNTRACKED | no KTP repo holds a source for it |
| EXTERNAL | someone else's software we run unmodified (upstream HLstatsX, a collaborator's repo, the Actions runner) |
| THIRD-PARTY | LinuxGSM, not ours |

Files from private repos are counted, not named. Loose scripts in home directories that nothing runs, backups
left in `/usr/local/bin`, and distro files are excluded.

## SUPERSEDED and UNVERIFIABLE-PIN, and why the rows now carry them

`scripts/check-live-script-inventory.py` holds this file to the repo it points at, and
`.github/workflows/config-tests.yml` runs it unconditionally on every push and PR. Until it existed nothing
read this file at all, and a row from it was cited twice as the live revision of a script.

A row is a dated measurement, so the repo moving on does not make it false — it makes it **mute**. What was
missing was any way for a reader to tell a row that still describes the repo tip from one the repo passed
weeks ago, and the second kind kept getting read as current state. So a row whose source path has changed in
this repo since its pinned commit carries the token **SUPERSEDED**: *this row no longer says anything about
what the host runs today.* The checker asserts the token in both directions — missing on an overtaken row
fails, and present on a row whose pin is still current fails too, which is what stops the token becoming a
permanent silencer once someone re-pins a row.

⛔ **A SUPERSEDED row cannot be repaired from a checkout.** Re-pinning it means re-reading the file on the
host; guessing a newer commit would restate the same defect with fresher-looking numbers. The checker takes
an `md5sum`-format file off a host (`--live-md5`) and will verify the live half when given one — that is the
one path that closes a row rather than re-dating it.

🔴 **A row can pin a commit that is NOT an ancestor of `main`, so nobody who clones this repo can check
it at all.** Such a row carries **UNVERIFIABLE-PIN**; the checker counts them, so read the count off a run
rather than off this paragraph. *(There were three: `ktp-data-server-health.sh` was re-pinned by a host read
on 2026-10-10, and `ktp-demo-cleanup-auto.sh` and `ktp-demo-offsite.sh` on 2026-12-02 — see below.)*
🔑 **A pin is only provenance if a cloner can reach it**, and this was invisible
for weeks because the workstation that wrote the rows still held the dangling objects — the checker's first
CI run was the first time anything asked. Reachability is therefore the test, not whether the object happens
to be in your clone; those rows get no md5 and no supersession verdict, because a fresh clone cannot compute
one. ⛔ Re-pinning them needs a read on the host, same as a SUPERSEDED row.

## Two rows re-pinned by a host read, 2026-10-10

✅ **`/usr/local/bin/ktp-hltv-liveness.sh` is CLOSED** — re-pinned from a read on the data server and
carrying neither token. Its live `md5sum` `a6eb2520…` equals the blob at `9aecea8752`, which is also the
tip of that path on `main`. Controls on the probe: both real paths hashed, and a nonexistent path under the
same directory reported missing rather than silently skipped. The box's own `ktp-install --report` agrees on
the bytes and names the same source commit, and `NEIN-DEPLOY.md` records the install (`dpl-f806`, `9d7072d0`
→ `a6eb2520`).

⚠️ **`/usr/local/bin/ktp-data-server-health.sh` is re-pinned and VERIFIED against the box — and it
carries SUPERSEDED again, correctly.** Its live `md5sum` `065f4ad7…` equals the blob at `1ae8b9c09f`, so
the pin is right about what is installed; but `ce8989a312` touched that same path on 2026-10-10 17:20, about
seven hours after the read, so the repo now sits ahead of the box. ⛔ **Do not “fix” that by re-pinning to
`ce8989a312`:** the live md5 is `1ae8b9c09f`'s blob, not `ce8989a312`'s (`dce19827…`), so a fresher-looking
pin would restate the precise defect this file exists to catch.

🔑 **THE TWO TOKENS ARE NOT THE SAME KIND OF CLAIM, WHICH IS WHY ONE CLOSED FOR GOOD AND THE OTHER CAME
STRAIGHT BACK.** `UNVERIFIABLE-PIN` is a defect in the ROW — it pinned a commit reachable from no ref, so no
cloner could check it — and a host read fixes that permanently. `SUPERSEDED` is a statement about the BOX:
the repo has moved past what is installed, and **only an install clears it.** ➡️ **So read this row's
SUPERSEDED as an install being owed, not as the row being stale** — the owed install here is `ce8989a312`,
which stops the health sweep re-reporting a delivered weekly-outlier finding as a failed unit.

🔑 **THE TRAP THAT MADE THIS WORTH DOING, AND IT IS THE INVERSE OF THE ONE ABOVE: a SUPERSEDED row reads as
evidence that nothing was installed.** The health row was cited as the live revision and had to be walked back
(`changelog.d/2026-10-07-health-capture-per-half-leg.md`) — that is the documented direction. But the same row
was then cited the OTHER way: *the inventory still pins the superseded blob, so nothing was installed.* Both
installs had in fact happened, and the box's `ktp-install --report` had said so the whole time. ⛔ **A mute row
is mute in both directions.** ➡️ **`ktp-install --report` on the host is the current record; this file is a
baseline that predates it.** A row here settles nothing about the box without a read there.

## Three rows re-pinned by an install, 2026-12-02

`/opt/support-web/app/poller.py`, `/opt/support-web/tools/run_poller.py` and
`/usr/local/bin/ktp-data-server-health.sh` were installed from `aaff71d112` with
`ktp-install`, which recorded them in the box's `DEPLOYED.tsv`. Their rows now pin
that commit and carry no `SUPERSEDED`. That clears the health row's owed install
described above. The systemd units for the poller were not replaced in that
install.

## Nine rows re-pinned by the evening install, 2026-12-02

A later `ktp-install` on the data server took six files from `be20af473a` (#976:
`a2s.py`, `ktp-verify-deploy`, `ktp-precache-audit`, `ktp-perf-rollup`,
`hltv-demo-renamer.py`, and the new `ktp_fleet_topology.py`, which gets a row here
for the first time), `ktp-data-server-health.sh` from `b62a0af26e` (#978), and
`hltv-restart-all.sh` and `ktp-systemd-alert` from `17d086b926` (#980). Their live
`md5sum`, read on the host at about 18:10 ET and recorded in its install ledger,
equals the blob at each commit. Those rows pin it and carry no `SUPERSEDED`.

## Three rows re-pinned by a host read, 2026-12-02 evening

Read with `md5sum` on the data server at about 18:45 ET. `/home/hltvserver/hltv-api.py` was
installed at 15:42:51 ET by `ktp-install --template` from `2a2677e010`; it is a filled template,
so its md5 is checked against the host, not the blob, and `scripts/hltv-api.py.example` is
unchanged between that commit and `main`. `/opt/lan-web/app/audit.py` and `bracket.py` equal the
blob at `3ecfc780f5` (#970), the last commit to touch either path. All three now carry no
`SUPERSEDED`.

## Rows re-pinned by a host read, 2026-12-02

Every data-server path in this file, and every path in the box's `DEPLOYED.tsv`, was hashed read-only
on 2026-12-02 (a nonexistent path reported missing as the control). This followed the 2026-12-01
`ktp-install` of 22 files (19 of them from this repo at `a5f3f7f`) and the lan-web deploy at
the same commit. Where the live md5
equals the blob on `main`, the row now pins the last commit to touch that path and carries no token;
the two `UNVERIFIABLE-PIN` demo rows closed the same way. Rows for installed files that were never
inventoried were added from the same read.

A second group went live about 00:35-00:45 ET on 2026-12-02 and was re-read the same way: on the data
server `ktp-hitreg-score.sh` and `ktp-credential-carrier-purge.sh` (new rows) and
`/opt/lan-web/tools/reset_for_event.py`; on all five game hosts `ktp-report-core` and
`ktp-fleet-health.sh`, installed directly rather than by `ktp-install`. Each equalled `main` when read.
#965 then changed `reset_for_event.py` and five `lan-web/app` modules after that deploy, so those rows
carry `SUPERSEDED` again.

Still `SUPERSEDED` after the read, because the box is behind `main`: on the game hosts
`ktp-scheduled-restart.sh`, which was not re-read. A later host read on 2026-12-02 found it at
`4c5297d20e01d7910a2056cfdd8ae49e` (mtime 2026-09-10) on all five, unchanged; the rows stay
`SUPERSEDED` because #980 changed the template and installing it on the game hosts has not been
authorized. *(2026-12-02: `lan_admin.py` was listed here too; it
was installed at `d8ed5e7383` that day, with `reset_for_event.py`, after the #965 deploy, and the five
#965 app files were re-read equal to `main`. The four #966 scripts were reinstalled the same day, together with
`ktp_hostkeys.py`, which they now import.)* Also on the game hosts, `ktp-log-rotation.sh` is added on all five and the
`ktp-kernel-update.sh` rows are gone: it was removed from all five hosts on 2026-12-02 and deleted from
this repo the same day.

Four `RETIRED` support-web rows had pinned a blob the box does not hold (`config.py`, `main.py`,
`store.py`, `tiers.py`); they now pin the commit whose blob equals the live file.

## Rows re-pinned by a host read, 2026-12-06

Every path in this file was hashed read-only with `md5sum` on its host on 2026-12-06, after the
`ktp-install` of 2026-12-04 (`ktp-install-freshness.sh`, `ktp-render-banlist.sh`), the data-server
install of 2026-12-05 from `42c53ab640`, the game-host installs the same day (the restart script,
`ktp-report-core`, and the chrt service) and the lan-web deploy. Controls on every host: a nonexistent
path reported missing, and on the data server `/etc/hostname` hashed. Of the 103 read paths that the
box's `DEPLOYED.tsv` also lists, 75 agree with its last line. The other 28 were written outside
`ktp-install`: 26 lan-web files (lan-web deploys by its own path, so the ledger keeps their first
install), `/opt/ktp-backup.sh` (hand-edited) and `ktp-credential-carrier-purge.sh` (below).

Where the live md5 equals the blob at `main`, the row now pins the last commit to touch that path and
carries no token. That closed 34 data-server rows (21 lan-web files and 13 scripts, among them
`ktp-install-freshness.sh` and `ktp-render-banlist.sh`), the filled `hltv-api.py` (its template at
`42c53ab640` is byte-identical to `main`'s), and on all five game hosts `ktp-report-core` and the
templated `ktp-scheduled-restart.sh`. The `hlstats.pl` row moved to `KTPHLStatsX` `b2b39a8655`, which
the box installed on 2026-12-06. The generated `ktp-apply-chrt.sh` rows carry the regenerated md5s.

Still `SUPERSEDED` after the read:

- `ktp-stats-export.py`: the box holds the blob at `ae5485377f` (installed 2026-12-05); `c66e0bf2f9`
  changed the source after that install. The row now pins what the box holds.
- `ktp-tier2-stack-drift.py`: unchanged on the box since 2026-12-02 (`a7e12155`); `main` has moved on.
- `ktp-credential-carrier-purge.sh`: left as it was, because its install is held. The box does not hold
  the pinned `11bcd4a9` either: it holds `beb75809`, the blob at `76259b6`, written at 2026-12-03 13:15 ET
  outside `ktp-install` (no `DEPLOYED.tsv` line), and `main` has moved past both.

## Rows re-pinned by a host read, 2026-12-07

Every data-server path in this file, plus every `.py` under `/opt/lan-web/app`, `/opt/lan-web/tools`
and `/opt/lan-web/migrate.py`, was hashed read-only with `md5sum` on 2026-12-07, after the lan-web deploy
from `fb3ad2c859` and the 2026-12-06 `ktp-install` of `ktp_hostkeys.py` and
`ktp-credential-carrier-purge.sh`. Controls: a nonexistent path under `/opt/lan-web/app` reported missing,
and `/etc/hostname` hashed. The lan-web file set on the box is the same as `sites/lan-web` on `main`
(58 `.py` files each side, none missing in either direction).

Where the live md5 equals the blob at `main`, the row now pins the last commit to touch that path and
carries no token. That closed the nine lan-web rows the wave-8 PRs had marked `SUPERSEDED` (`config.py`,
`ics.py`, `main.py`, `mapskip.py`, `notify.py`, `schedule.py`, `seeding.py`, `stations.py`, `veto.py`) and
the `ktp_hostkeys.py` and `ktp-credential-carrier-purge.sh` rows. 26 lan-web modules that were installed
but never inventoried got rows from the same read.

Still `SUPERSEDED` after the read, because the box still holds the pinned blob and `main` has moved on
(an install is owed, not a re-pin):

- `ktp-render-banlist.sh` (`ee15a778`, the blob at `9be28f370f`).
- `ktp-stats-export.py` (`7afb2866`, the blob at `ae5485377f`).
- `ktp-tier2-stack-drift.py` (`a7e12155`, the blob at `d8ed5e7383`).

## Rows re-pinned by a host read, 2026-12-11

Every row that carried `SUPERSEDED` was hashed read-only with `md5sum` on 2026-12-11, after the
2026-12-10 lan-web deploys and the `ktp-install` runs of 2026-12-07 and 2026-12-10, and checked against
`ktp-install --report`. Controls: a nonexistent path under `/opt/lan-web/app` reported missing, and
`/etc/hostname` hashed.

Where the live md5 equals the blob at `main`, the row now pins the last commit to touch that path and
carries no token. That closed 24 rows: 17 lan-web app modules (among them `seeding.py`, `audit.py`,
`registration.py` and `admin_audit.py`, which #1136 and #1148 had marked), `tools/load_match_scoreboard.py`,
and `hltv-demo-renamer.py`, `ktp-credential-carrier-purge.sh`, `ktp-data-server-health.sh`,
`ktp-stats-export.py`, `ktp-tier2-heartbeat.sh` and `ktp-tier2-stack-drift.py`.

Still `SUPERSEDED` after the read:

- `templating.py`: the box holds the blob at `cd880e3aff`; #1158 changed it on 2026-12-11 and has not
  been deployed. The row now pins what the box holds.
- `ktp-render-banlist.sh`: still `ee15a778`, the blob at `9be28f370f`. The 1024-row cap install is held
  until AdminAudit 2.11.0 is on all 24 game servers.

## Rows re-pinned by a host read, 2026-12-12

`/opt/ktp-backup.sh` and `/opt/hlstatsx/scripts/hlstats.pl` were hashed read-only with `md5sum` on
2026-12-12. Controls: a nonexistent path under `/opt` reported missing, and `/etc/hostname` hashed. Both
had been rewritten by `ktp-install` on 2026-12-10 (the box's `DEPLOYED.tsv` lines), so their rows no
longer described the box, and neither carried a token:

- `/opt/ktp-backup.sh` is now `3bb7e389`, the example installed as written from `a461f5e1b3`
  (12:05:50 ET 12-10, previous md5 `b651bce9`). That blob is unchanged on `main`, so the row reads MATCH
  and the DRIFT section that used to follow this one is gone. The old hand-edited copy differed in its
  exit code on failure (1, not 2), in deleting only the failed dump, and in lacking the `KTP_BACKUP_*`
  overrides; the first weekly run on the example is Sunday 2026-12-13 03:00.
- `/opt/hlstatsx/scripts/hlstats.pl` is now `b4572f6d`, installed from `KTPHLStatsX` `734c6dccc5`
  (12:41:03 ET 12-10), whose blob equals `main`'s.

## Rows re-pinned by a host read, 2026-12-12 night

After the lan-web deploy and the `ktp-install` runs from `main` at `5cb152d78c` late on 2026-12-12 ET,
every data-server path in this file, plus every `.py` under `/opt/lan-web`, was hashed read-only with
`md5sum`. Controls: a nonexistent path under `/opt/lan-web/app` reported missing, and `/etc/hostname`
hashed. Each changed live md5 equals the blob at `5cb152d78c`, so the rows pin the last commit to touch
that path and carry no token.

That closed the ten data-server rows that carried `SUPERSEDED` and had moved: eight lan-web app modules
(`admin_registration_view.py`, `common.py`, `config.py`, `main.py`, `registration.py`, `schedule.py`,
`templating.py`, `veto.py`), `ktp-data-server-health.sh`, and the `lan-web.service` table row, which
is now an install from this repo instead of a July hand-install. The `sites-enabled/lan-web` row moved
to the patched md5 and stays DRIFT, because certbot edits that file in place.

New rows (37): `ktp-lan-traffic.py` with its service and timer, `conf.d/ktp-gzip-text.conf`, and
the live lan-web modules that had no row, among them everything under `app/routes/`.
The MATCH total and the list summary had each read one short (114 rows listed under
"113"); both now count the rows. `/opt/lan-web/tests/` is not inventoried: the deploy does not ship tests, and the copies there are old.

Still `SUPERSEDED`: `ktp-render-banlist.sh`, unchanged (`ee15a778`, held for AdminAudit 2.11.0).

## Rows re-pinned by a host read, 2026-12-13

After the lan-web deploy from `main` at `337dbd4246` on 2026-12-13 (#1184, #1186, #1187), the four
inventoried modules it shipped were hashed read-only with `md5sum`. Controls: a nonexistent path under
`/opt/lan-web/app` reported missing, and `/etc/hostname` hashed. Each live md5 equals the blob at
`337dbd4246` and at the current `main`, so the rows pin the last commit to touch that path and carry
no token. That closed the four lan-web rows that carried `SUPERSEDED`: `config.py` and
`match_stats.py` (the `sites/wsdod` rename) and `legacy_editions.py` and `source_tags.py` (the
open-redirect fix). The deploy's `static/site.css` and templates have no rows.

Still `SUPERSEDED`: `ktp-render-banlist.sh`, unchanged (`ee15a778`, held for AdminAudit 2.11.0).

## Rows added by a host read, 2026-12-13

The five files #1166 installed on the data server on 2026-12-11 had no rows. Each was hashed
read-only with `md5sum` on 2026-12-13 (control: a nonexistent path reported missing), and each live
md5 equals the blob at the last commit to touch that path, which is also what the box's install
ledger records. `ktp-pending-restarts.py` carries `SUPERSEDED` because the MySQL hold notice
changes it. `/etc/apt/apt.conf.d/52ktp-unattended-mysql-blacklist` gets a row once it is installed.

## Rows re-pinned by a host read, 2026-12-14

After the `ktp-install` runs of 2026-12-14 (from `56246c59ce` for `ktp-render-banlist.sh`, then from
`a3d385628f` for the rest) and the lan-web deploy from `a3d385628f` (`provision/deploy-lan-web.sh`),
every data-server path in this file was hashed read-only with `md5sum`. Controls: a nonexistent path
under `/opt/lan-web/app` reported missing, and `/etc/hostname` hashed. Each changed live md5 equals the
blob at `a3d385628f` and is what the box's install ledger records, so the rows pin the last commit to
touch that path and carry no token.

That closed every row that carried `SUPERSEDED`: ten lan-web app modules, the `ktp-lan-traffic.py`
script and its service, `ktp-ac-retention.sh`, `ktp-pending-restarts.py`, and
`ktp-render-banlist.sh` (the 1024-row cap install). The `sites-enabled/lan-web` row moved to the md5
left by `nginx-lan-invite-mask.patch` (#1200) and stays DRIFT, because certbot edits that file in place.

New rows (3): the `ktp-lan-traffic.service` OnFailure drop-in,
`/etc/logrotate.d/ktp-mysql-slow-log`, and `/etc/apt/apt.conf.d/52ktp-unattended-mysql-blacklist`.

## Rows re-pinned by a host read, 2026-12-14 (afternoon)

After the CI install of `ktp-fastdl-indexes.py` from `711a254cb2` (#1207) at 14:59 ET and the
`ktp-install` of `ktp-ac-retention.sh` from `562575f854` (#1208) at 16:26 ET, both files were hashed
read-only with `md5sum` on the data server. Controls: a nonexistent path under `/opt/lan-web/app`
reported missing, and `/etc/hostname` hashed. Each live md5 equals the blob at the last commit to touch
that path and is the newest line for it in the box's install ledger, so both rows drop `SUPERSEDED`.

The lan-web deploy from `562575f854` (#1209) changed `app/static/chrome.css` and
`app/templates/_site_header.html`. Neither has a row (static files and templates are not inventoried),
so nothing here moved for it.

## Rows re-pinned by a host read, 2026-12-17

After the lan-web deploys of 2026-12-17 (`provision/deploy-lan-web.sh` from `8f6676e5c8` for #1216 at
13:38 ET, then from `3081daffb2` for #1217, #1221 and #1224 at 18:57 ET), every `.py` under
`/opt/lan-web/app` and `/opt/lan-web/tools`, plus `/opt/lan-web/migrate.py`, was hashed read-only with
`md5sum`. Controls: a nonexistent path under `/opt/lan-web/app` reported missing, and `/etc/hostname`
hashed. Each live md5 equals the blob at `3081daffb2`, so the rows pin the last commit to touch that path
and carry no token.

That closed the 14 lan-web rows that carried `SUPERSEDED`: eight by #1216, one by #1221 and five by
#1224. New rows (2): `app/team_matches.py` (#1224) and `tools/strip_photo_exif.py`, which had been
deployed without a row.

## Rows added by a host read, 2026-12-19

Two scripts installed on 2026-12-17 had no row: `ktp-lan-offsite.sh` with its cron file (#1220, installed
by `ktp-install` from the merge `e11fbd4c` at about 19:00 ET) and `weekly_outliers.py` (#1199, installed
by `ktp-install` from `8f6676e5` at 13:32 ET). All three files were hashed read-only with `md5sum`.
Controls: a nonexistent path under `/usr/local/bin` reported missing, and `/etc/hostname` hashed. Each live
md5 equals the blob at the last commit to touch its source path, so the rows pin that commit and carry no token.

## Rows re-pinned by a host read, 2026-12-21

After the 2026-12-21 deploys from `b2ea3cd24b` (lan-web through `provision/deploy-lan-web.sh` at 17:52 ET
for #1233, #1235 and #1236; `ktp-install` at about 17:50 ET for #1230, #1234 and #1237; and
`deploy-restart-script.py` at 17:52 ET for #1235 on all five game hosts), every lan-web row's live path, the
six data-server files and `/home/dodserver/ktp-scheduled-restart.sh` on each game host were hashed read-only
with `md5sum`. Controls: a nonexistent path under `/opt/lan-web/app` reported missing, and `/etc/hostname`
hashed. Each live md5 equals the blob at the last commit to touch its source path, so the rows pin that
commit and carry no token. The restart script is a filled template, the same md5 on all five hosts.

That closed every row that carried `SUPERSEDED` by #1227, #1230, #1233, #1234, #1235, #1236 or #1237. Nine
lan-web rows (`admin_audit.py`, `bracket.py`, `ics.py`, `next_match.py`, `stations.py`, `team_matches.py`,
`routes/admin_routes.py`, `routes/bracket_routes.py`, `routes/mappoll_routes.py`) had moved with the lan-web
deploy of 2026-12-20 without a re-pin; they are re-pinned to what the box holds. New row (1):
`/etc/systemd/system/ktp-weekly-outliers.service` (#1237), installed without a row before.

## Rows re-pinned by a host read, 2026-12-22

After the 2026-12-22 installs from `ca77394c78` (`ktp-install` at 06:08 ET for #1242 and #1244, then lan-web
through `provision/deploy-lan-web.sh` at 06:10 ET for #1243, #1246 and #1247), the live path of every row in
the data server section was hashed read-only with `md5sum`. Controls: a nonexistent path under
`/opt/lan-web/app` reported missing, and `/etc/hostname` hashed. Each re-pinned row's live md5 equals the blob
at the last commit to touch its source path, so those rows pin that commit and carry no token.

That closed every row that carried `SUPERSEDED`: ten lan-web app modules, `ktp-tier2-stack-drift.py`,
`ktp-install` and `ktp-install-freshness.sh`. The `hlstats.pl` row, which this repo's checker cannot test
without a host read, moved too: `ktp-install` put `0fd6327064` of `KTPHLStatsX` on the box at 06:11 ET.

## Rows re-pinned by a host read, 2026-12-22 (evening)

After the `ktp-install` of `ktp-tier2-stack-drift.py` at 21:09 ET and the lan-web deploy at 21:11 ET, both
from `b3fb92b1fb`, the live path of every row in the data server section and every `.py` under
`/opt/lan-web/app` and `/opt/lan-web/tools`, plus `/opt/lan-web/migrate.py`, was hashed read-only with
`md5sum`. Controls: a nonexistent path under `/opt/lan-web/app` reported missing, and `/etc/hostname`
hashed. The drift checker's live md5 equals the blob at `b3fb92b1fb`, so its row pins the last commit to
touch it and drops `SUPERSEDED`; no other row had moved. The lan-web deploy changed static files, templates
and `rules_default.json`, none of which have rows, and every lan-web `.py` equals its blob at `b3fb92b1fb`.

New row (1): `app/event_format.py`, on the box from an earlier lan-web deploy without a row.

## Rows re-pinned by a host read, 2027-01-01

The live path of every row in this file was hashed read-only with `md5sum` on the data server and the five game
hosts, plus every `.py` under `/opt/lan-web/app` and `/opt/lan-web/tools`. Controls on each host: `/etc/hostname`
hashed, and a nonexistent path reported missing. Each re-pinned row's live md5 equals the blob at the last
commit to touch its source path, so those rows pin that commit and carry no token. The restart script is a
filled template, one md5 on all five hosts, pinned to the template's last change before it was installed.

That closed every row that carried `SUPERSEDED`: the lan-web app modules and `tools/build_lan_reports.py`,
`amxx_version.py`, `ktp-data-server-health.sh`, `ktp-stats-export.py`, `ktp-verify-deploy`,
`weekly_outliers.py`, and `ktp-scheduled-restart.sh` on each game host. The `hlstats.pl` row, which this repo's
checker cannot test without a host read, had moved too. Dates in the re-pinned rows are the files' own
modification times. The `RETIRED` rows are still absent from the box.

New rows: `app/checkin.py`, `app/dropped.py`, `app/on_now.py` and `app/servers.py` of lan-web, and
`/home/dodserver/ktp-verify-post-swap.sh` on each game host.

## Data server

DRIFT 1, TEMPLATED 1, EXTERNAL 5, MATCH 222 (11 of them RETIRED).

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/usr/local/bin/ktp-lan-offsite.sh` | `472d881d` | MATCH | `KTPInfrastructure:scripts/ktp-lan-offsite.sh` @ `ca0ff33081` | full md5 `472d881d29d769771c4153f6a6ddb8bd`; root 755; installed by `ktp-install` 2026-12-17 from `e11fbd4c`, read 2026-12-19; LAN uploads to the Storage Box, daily 07:15 |
| `/etc/cron.d/ktp-lan-offsite` | `ee630299` | MATCH | `KTPInfrastructure:scripts/cron.d/ktp-lan-offsite` @ `ef5e4b93e0` | full md5 `ee63029979928a425d63090abe9e45c2`; root 644; installed with the script above, read 2026-12-19 |
| `/usr/local/bin/weekly_outliers.py` | `0c628b17` | MATCH | `KTPInfrastructure:scripts/weekly_outliers.py` @ `316fb0be79` | full md5 `0c628b17eabd8398762ecc1d152fff68`; installed 2027-01-01 16:03 ET, read 2027-01-01; root 755; run by `ktp-weekly-outliers.timer` |
| `/etc/systemd/system/ktp-weekly-outliers.service` | `b90a3254` | MATCH | `KTPInfrastructure:scripts/systemd/ktp-weekly-outliers.service` @ `4a58effb80` | full md5 `b90a32544fac1d462a1f1d3251c0836b`; installed 2026-12-21 about 17:50 ET by `ktp-install` from `b2ea3cd24b`, read 2026-12-21; the unit `ktp-weekly-outliers.timer` starts |
| `/usr/local/bin/ktp-fleet-audit.sh` | `b887c510` | MATCH | `KTPInfrastructure:scripts/ktp-fleet-audit.sh` @ `b38f4b6c1d` | full md5 `b887c5102c64bba5c577c40dd9c662b1`; installed by `ktp-install` 2026-12-01, which ended the DRIFT row this replaced (an em-dash double-encoded in transit) |
| `/opt/ktp-tier2-runner/curl_smoke.py` | `4f688004` | MATCH | `KTPInfrastructure:scripts/curl_smoke.py` @ `59ad3f93d2` | full md5 `4f688004d8c070e8d589ead2703446ae`; root 644; imports `tests.smoke.rcon` from the runner's `_work` checkout |
| `/usr/local/bin/ktp-identity-reconcile-fetch.sh` | `ad9a5f53` | MATCH | `KTPInfrastructure:scripts/ktp-identity-reconcile-fetch.sh` @ `8d8fdccf21` | full md5 `ad9a5f53f2d134aad40448ec7735e70c`; root 750; its unit files are versioned in a private repo; reads `GH_TOKEN` from the unit's EnvironmentFile |
| `/home/hltvserver/hltv-api.py` | `eceb5a7b` | TEMPLATED | `KTPInfrastructure:scripts/hltv-api.py.example` @ `b5ed424b25` | Full md5 `eceb5a7be8a2f8e34d39b02bb54b4198`; installed 2026-12-05 07:53 ET by `ktp-install --template` from `42c53ab640` (the box's install ledger), whose template is byte-identical to the one pinned here. Filled, so the md5 differs from the blob: the live key line replaces the template's. Holds a live `AUTH_KEY`, so it can never be tracked verbatim; `scripts/check-hltv-api-drift.py` is how the two get compared. See § hltv-api drift. |
| `/opt/ktp-backup.sh` | `3bb7e389` | MATCH | `KTPInfrastructure:scripts/ktp-backup.sh.example` @ `8a24f7ef3b` | full md5 `3bb7e389dd0511a3485459d93c80fe7b`; the example installed as written by `ktp-install` 2026-12-10 from `a461f5e1b3`, read 2026-12-12. Replaced the hand-edited DRIFT copy `b651bce9`. |
| `/etc/systemd/system/lan-web.service` | `bd550dd9` | MATCH | `KTPInfrastructure:sites/lan-web/deploy/lan-web.service` @ `41c794899e` | full md5 `bd550dd96daf57907d3679a6bdb144d4`; installed late 2026-12-12 ET by `ktp-install` from `5cb152d78c`, read the same night, which replaced the July hand-install `dcb115a5`. Its drop-in `lan-web.service.d/10-after-time-sync.conf` (`17362d56`) is on the manifest from `scripts/systemd/dropins/` |
| `/etc/nginx/sites-enabled/lan-web` | `99d83b18` | DRIFT | `KTPInfrastructure:sites/lan-web/deploy/nginx-lan.conf.example` | full md5 `99d83b180b42c31439717144c61f2735`, read 2026-12-14 after `sites/lan-web/deploy/nginx-lan-invite-mask.patch` (#1200) was applied to the previous `f9be72d9` (itself the result of `nginx-lan-access-log.patch` on `26040a05`). A plain file, not a link into `sites-available/`. certbot writes its TLS and port-80 blocks in place, and it adds the www-to-apex redirect and the hand-deploy-fossil 404 that the example lacks, so no blob can equal it |
| `/opt/hlstatsx/scripts/hlstats-awards.pl` | `c2c1f750` | EXTERNAL | — | upstream HLstatsX:CE, not carried in KTPHLStatsX |
| `/opt/hlstatsx/scripts/hlstats-resolve.pl` | `a2d98cd3` | EXTERNAL | — | upstream HLstatsX:CE, not carried in KTPHLStatsX |
| `/opt/hlstatsx/scripts/proxy-daemon.pl` | `7bc0f6c3` | EXTERNAL | — | upstream HLstatsX:CE, not carried in KTPHLStatsX |
| `/opt/hud-observer/backend/src/app.ts` | `93f7d7d6` | EXTERNAL | — | KTPHudObserver, maintained upstream by a collaborator; md5 re-read 2026-12-02 (was `b8e5e0c3`), not compared with upstream since |
| `/opt/ktp-tier2-runner/actions-runner/runsvc.sh` | `54a82414` | EXTERNAL | — | GitHub Actions runner; md5 re-read 2026-12-02 (was `aa5d79f1`) |
| `/opt/hlstatsx/scripts/selftest-getproperties.pl` | `ef4e9542` | MATCH | `KTPHLStatsX:scripts/selftest-getproperties.pl` @ `7ca69892b4` | an older version than the repo's tip |
| `/usr/local/bin/ktp-tier2-stack-drift.py` | `4aa9d263` | MATCH | `KTPInfrastructure:scripts/ktp-tier2-stack-drift.py` @ `e7cd28dc74` | full md5 `4aa9d2639c941449a0a7201e26014fca`; installed 2026-12-22 21:09 ET by `ktp-install` from `b3fb92b1fb`, read 2026-12-22 |

<details><summary>162 files match the tip of their source</summary>

- `/etc/apt/apt.conf.d/52ktp-unattended-mysql-blacklist` `72530cea` = `KTPInfrastructure:ops/data-server/apt/apt.conf.d/52ktp-unattended-mysql-blacklist` @ `a719914f19` (installed 2026-12-14 13:06 ET by `ktp-install` from `a3d385628f`, read the same day; new row)
- `/etc/logrotate.d/ktp-mysql-slow-log` `37b5736e` = `KTPInfrastructure:scripts/ktp-mysql-slow-log.logrotate` @ `c56b614679` (installed 2026-12-14 13:06 ET by `ktp-install` from `a3d385628f`, read the same day; new row)
- `/etc/needrestart/conf.d/50-ktp-no-auto-restart.conf` `a81208b8` = `KTPInfrastructure:ops/data-server/needrestart/conf.d/50-ktp-no-auto-restart.conf` @ `b01411c52b` (installed 2026-12-11 from `4506329c96` via ktp-install, read 2026-12-11)
- `/etc/nginx/conf.d/ktp-gzip-text.conf` `875a4df4` = `KTPInfrastructure:ops/data-server/nginx/conf.d/ktp-gzip-text.conf` @ `41c794899e` (installed late 2026-12-12 ET by `ktp-install` from `5cb152d78c`, read the same night; new row)
- `/etc/systemd/system/ktp-lan-traffic.service` `fc7e6772` = `KTPInfrastructure:scripts/systemd/ktp-lan-traffic.service` @ `04b3a2c478` (installed 2026-12-14 13:06 ET by `ktp-install` from `a3d385628f`, read the same day)
- `/etc/systemd/system/ktp-lan-traffic.service.d/00-ktp-onfailure-alert.conf` `8c80a102` = `KTPInfrastructure:scripts/systemd/dropins/ktp-lan-traffic.service.d/00-ktp-onfailure-alert.conf` @ `f62f5e756f` (installed 2026-12-14 13:06 ET by `ktp-install` from `a3d385628f`, read the same day; new row)
- `/etc/systemd/system/ktp-lan-traffic.timer` `56e334d0` = `KTPInfrastructure:scripts/systemd/ktp-lan-traffic.timer` @ `83e70c9484` (installed late 2026-12-12 ET by `ktp-install` from `5cb152d78c`, read the same night; new row)
- `/etc/systemd/system/ktp-pending-restarts.service` `02f772fd` = `KTPInfrastructure:scripts/systemd/ktp-pending-restarts.service` @ `b01411c52b` (installed 2026-12-11 21:47 ET by `ktp-install` from `4506329c96`, read 2026-12-13; new row)
- `/etc/systemd/system/ktp-pending-restarts.timer` `b9ec5b8f` = `KTPInfrastructure:scripts/systemd/ktp-pending-restarts.timer` @ `b01411c52b` (installed 2026-12-11 21:47 ET by `ktp-install` from `4506329c96`, read 2026-12-13; new row)
- `/home/hltvserver/hltv-wrapper.sh` `26f31b0a` = `KTPInfrastructure:scripts/hltv-wrapper.sh` @ `5df1d26d2a`
- `/opt/hlstatsx/scripts/hlstats.pl` `fde2b5c9` = `KTPHLStatsX:scripts/hlstats.pl` @ `36cc25e008` (full md5 `fde2b5c98707c638d9e37d50dbb04041`; installed 2027-01-01 20:06 ET, read 2027-01-01)
- `/opt/lan-web/app/__init__.py` `50d47166` = `KTPInfrastructure:sites/lan-web/app/__init__.py` @ `400fc02df7` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/admin_audit.py` `0c0d753d` = `KTPInfrastructure:sites/lan-web/app/admin_audit.py` @ `d0ebe14fc3` (full md5 `0c0d753dad04e91eb0922b026767ed51`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/admin_registration_view.py` `ad259f7c` = `KTPInfrastructure:sites/lan-web/app/admin_registration_view.py` @ `d0ebe14fc3` (full md5 `ad259f7c093e6b7b10040477c54ace7e`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/admin_runsheet.py` `e3e15745` = `KTPInfrastructure:sites/lan-web/app/admin_runsheet.py` @ `be38fb73cf` (full md5 `e3e15745c5bd621ef742fe6b3d037932`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/announcements.py` `c9462063` = `KTPInfrastructure:sites/lan-web/app/announcements.py` @ `6b0dd4e42d` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/audit.py` `db70eb50` = `KTPInfrastructure:sites/lan-web/app/audit.py` @ `2797587ddd` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/app/auth.py` `02905a07` = `KTPInfrastructure:sites/lan-web/app/auth.py` @ `c3a2650776` (read 2026-12-06)
- `/opt/lan-web/app/awards.py` `c8b7ffc0` = `KTPInfrastructure:sites/lan-web/app/awards.py` @ `7f40a0ba42` (read 2026-12-06)
- `/opt/lan-web/app/bracket.py` `6aa56c74` = `KTPInfrastructure:sites/lan-web/app/bracket.py` @ `592bb9d279` (full md5 `6aa56c747a933a8c7c7e15f21240fc51`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/caching.py` `689b8a18` = `KTPInfrastructure:sites/lan-web/app/caching.py` @ `f269674cf1` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/app/captain_reach.py` `1456c966` = `KTPInfrastructure:sites/lan-web/app/captain_reach.py` @ `f1dd1fadd7` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/checkin.py` `fcc1dd5f` = `KTPInfrastructure:sites/lan-web/app/checkin.py` @ `d0ebe14fc3` (new row; full md5 `fcc1dd5fdfef9e2193e03e6e29af3a41`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/common.py` `d2245f82` = `KTPInfrastructure:sites/lan-web/app/common.py` @ `ad0fd6952b` (full md5 `d2245f8292760948cd498ae3cf8b8499`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/config.py` `4cb40b0a` = `KTPInfrastructure:sites/lan-web/app/config.py` @ `776e6d8ccd` (full md5 `4cb40b0af5508c3c6eb63eb8c1af548e`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/db.py` `4886535f` = `KTPInfrastructure:sites/lan-web/app/db.py` @ `5cc14ecdc0`
- `/opt/lan-web/app/demos.py` `84f26a6b` = `KTPInfrastructure:sites/lan-web/app/demos.py` @ `d0ebe14fc3` (full md5 `84f26a6b80b1ac5616403026988113c3`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/dropped.py` `2ef8b4f4` = `KTPInfrastructure:sites/lan-web/app/dropped.py` @ `d61c3c78ad` (new row; full md5 `2ef8b4f4c449ee94f60676c997f87349`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/errors.py` `dd6def8b` = `KTPInfrastructure:sites/lan-web/app/errors.py` @ `ad0fd6952b` (full md5 `dd6def8b46e88f84e0c96a26979c25c5`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/event_field.py` `11d22b76` = `KTPInfrastructure:sites/lan-web/app/event_field.py` @ `b4545b48db` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/event_format.py` `8400ef44` = `KTPInfrastructure:sites/lan-web/app/event_format.py` @ `d61c3c78ad` (full md5 `8400ef44e86d96d8f9473fe6807cf62a`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/exports.py` `caceda35` = `KTPInfrastructure:sites/lan-web/app/exports.py` @ `2797587ddd` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/forfeits.py` `0c961466` = `KTPInfrastructure:sites/lan-web/app/forfeits.py` @ `ad0fd6952b` (full md5 `0c961466dae292861854d4ba7a9519de`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/free_agents.py` `7fe6cc91` = `KTPInfrastructure:sites/lan-web/app/free_agents.py` @ `26ec199e31` (deployed 2026-12-11 from `4506329c96`, read 2026-12-11)
- `/opt/lan-web/app/home_feed.py` `ac8e483b` = `KTPInfrastructure:sites/lan-web/app/home_feed.py` @ `2230ebaadc` (full md5 `ac8e483b0018e74a5218274e8aa732f9`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/ics.py` `a1295244` = `KTPInfrastructure:sites/lan-web/app/ics.py` @ `53949c35b2` (deployed 2026-12-22 06:10 ET by `provision/deploy-lan-web.sh` from `ca77394c78`, read 2026-12-22)
- `/opt/lan-web/app/identity.py` `2984cf21` = `KTPInfrastructure:sites/lan-web/app/identity.py` @ `05f2331845` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/app/insights.py` `af07989d` = `KTPInfrastructure:sites/lan-web/app/insights.py` @ `d0ebe14fc3` (full md5 `af07989da5e500adadc484231e73120b`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/legacy_editions.py` `6966308a` = `KTPInfrastructure:sites/lan-web/app/legacy_editions.py` @ `31855749cb` (full md5 `6966308a4b87a6abf0742de99b265995`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/main.py` `4325d987` = `KTPInfrastructure:sites/lan-web/app/main.py` @ `83e70c9484` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night)
- `/opt/lan-web/app/mapskip.py` `5cf024aa` = `KTPInfrastructure:sites/lan-web/app/mapskip.py` @ `776e6d8ccd` (full md5 `5cf024aab5e4d677db7cdb214284b7a9`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/match_reports.py` `3bcda1b9` = `KTPInfrastructure:sites/lan-web/app/match_reports.py` @ `a346ab5aca` (full md5 `3bcda1b9f2e2583b60989312c723a972`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/match_slugs.py` `ff3a4125` = `KTPInfrastructure:sites/lan-web/app/match_slugs.py` @ `a12be3e8f9`
- `/opt/lan-web/app/match_stats.py` `5fcd527a` = `KTPInfrastructure:sites/lan-web/app/match_stats.py` @ `927102b86d` (deployed 2026-12-13 from `337dbd4246`, read 2026-12-13)
- `/opt/lan-web/app/next_match.py` `91759da4` = `KTPInfrastructure:sites/lan-web/app/next_match.py` @ `53949c35b2` (deployed 2026-12-22 06:10 ET by `provision/deploy-lan-web.sh` from `ca77394c78`, read 2026-12-22)
- `/opt/lan-web/app/notify.py` `ebb5f835` = `KTPInfrastructure:sites/lan-web/app/notify.py` @ `26ec199e31` (deployed 2026-12-11 from `4506329c96`, read 2026-12-11)
- `/opt/lan-web/app/on_now.py` `ab937d56` = `KTPInfrastructure:sites/lan-web/app/on_now.py` @ `ff9ac41f4c` (new row; full md5 `ab937d5654dca3e567f4fa2727c36456`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/paid.py` `45b6635d` = `KTPInfrastructure:sites/lan-web/app/paid.py` @ `8a3e95001b` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/app/parse.py` `71f46795` = `KTPInfrastructure:sites/lan-web/app/parse.py` @ `a12be3e8f9`
- `/opt/lan-web/app/photos.py` `c4b2a85b` = `KTPInfrastructure:sites/lan-web/app/photos.py` @ `bb5a800cf2` (deployed 2026-12-21 17:52 ET by `provision/deploy-lan-web.sh` from `b2ea3cd24b`, read 2026-12-21)
- `/opt/lan-web/app/placements.py` `bd103845` = `KTPInfrastructure:sites/lan-web/app/placements.py` @ `a12be3e8f9`
- `/opt/lan-web/app/registration.py` `d3b8ed4e` = `KTPInfrastructure:sites/lan-web/app/registration.py` @ `d0ebe14fc3` (full md5 `d3b8ed4e651abea04d6535329e805ed4`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/report_build.py` `e6a2f92b` = `KTPInfrastructure:sites/lan-web/app/report_build.py` @ `776e6d8ccd` (full md5 `e6a2f92bd7dc701a2a3f6e8947c41976`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/report_stats.py` `7d3cf3a1` = `KTPInfrastructure:sites/lan-web/app/report_stats.py` @ `1683afa601` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/app/result_flags.py` `56dbab73` = `KTPInfrastructure:sites/lan-web/app/result_flags.py` @ `ababfb8965` (full md5 `56dbab73af86f652f39d5959dbc25ecf`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/roster_history.py` `a7daab82` = `KTPInfrastructure:sites/lan-web/app/roster_history.py` @ `1bcb14fd11` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/routes/__init__.py` `d41d8cd9` = `KTPInfrastructure:sites/lan-web/app/routes/__init__.py` @ `3c4cbdcf1f` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/admin_routes.py` `0ded1e03` = `KTPInfrastructure:sites/lan-web/app/routes/admin_routes.py` @ `13eef8bbfc` (full md5 `0ded1e03aaceedc6e94202f41f577692`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/announcement_routes.py` `90ce20c9` = `KTPInfrastructure:sites/lan-web/app/routes/announcement_routes.py` @ `ad0fd6952b` (full md5 `90ce20c944688c4b45a18745d51ca785`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/api_routes.py` `26d1f0c7` = `KTPInfrastructure:sites/lan-web/app/routes/api_routes.py` @ `6b60f362e9` (full md5 `26d1f0c79c27fe97313e58a94fa74107`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/auth_routes.py` `dae6f144` = `KTPInfrastructure:sites/lan-web/app/routes/auth_routes.py` @ `d0ebe14fc3` (full md5 `dae6f1449e02bd6884e3ae626911de7c`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/bracket_routes.py` `c63f74e7` = `KTPInfrastructure:sites/lan-web/app/routes/bracket_routes.py` @ `592bb9d279` (full md5 `c63f74e7673c83650887999309109d15`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/checkin_routes.py` `26247b9d` = `KTPInfrastructure:sites/lan-web/app/routes/checkin_routes.py` @ `d0ebe14fc3` (full md5 `26247b9d8b778100adb0163f166d716b`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/demo_routes.py` `cf3f01f0` = `KTPInfrastructure:sites/lan-web/app/routes/demo_routes.py` @ `d0ebe14fc3` (full md5 `cf3f01f019e649414b025a62739571b6`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/extras_routes.py` `d8effc08` = `KTPInfrastructure:sites/lan-web/app/routes/extras_routes.py` @ `be38fb73cf` (full md5 `d8effc0883023787c30e8587aed485dd`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/free_agent_routes.py` `3fd03082` = `KTPInfrastructure:sites/lan-web/app/routes/free_agent_routes.py` @ `83e70c9484` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/identity_routes.py` `4add755d` = `KTPInfrastructure:sites/lan-web/app/routes/identity_routes.py` @ `2aaebfa97c` (deployed 2026-12-14 by `provision/deploy-lan-web.sh` from `a3d385628f`, read the same day)
- `/opt/lan-web/app/routes/insights_routes.py` `6c25274c` = `KTPInfrastructure:sites/lan-web/app/routes/insights_routes.py` @ `83e70c9484` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/mappoll_routes.py` `eaa4bc0e` = `KTPInfrastructure:sites/lan-web/app/routes/mappoll_routes.py` @ `be38fb73cf` (full md5 `eaa4bc0e2a2ba1e37e626eed411fd8cf`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/match_routes.py` `c02462de` = `KTPInfrastructure:sites/lan-web/app/routes/match_routes.py` @ `4794d5e007` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/paid_routes.py` `c57354fd` = `KTPInfrastructure:sites/lan-web/app/routes/paid_routes.py` @ `8a3e95001b` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/placements_routes.py` `4f738eee` = `KTPInfrastructure:sites/lan-web/app/routes/placements_routes.py` @ `2d970ec230` (full md5 `4f738eee874a48bb2c936a62db6e7e12`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/poll_routes.py` `98104704` = `KTPInfrastructure:sites/lan-web/app/routes/poll_routes.py` @ `a2a59d406e` (full md5 `981047045e2a43be26faba63b297b5fe`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/public.py` `dbbf6f1c` = `KTPInfrastructure:sites/lan-web/app/routes/public.py` @ `d0ebe14fc3` (full md5 `dbbf6f1c7c7babf848acb506046e84f2`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/registration_routes.py` `f142b1a3` = `KTPInfrastructure:sites/lan-web/app/routes/registration_routes.py` @ `d0ebe14fc3` (full md5 `f142b1a3fe27c9a90761483c5fc316e9`; deployed 2026-12-28 12:52 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/report_routes.py` `07ce64a3` = `KTPInfrastructure:sites/lan-web/app/routes/report_routes.py` @ `5955fabff6` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/rules_routes.py` `a69febf1` = `KTPInfrastructure:sites/lan-web/app/routes/rules_routes.py` @ `9f797049f5` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night; new row)
- `/opt/lan-web/app/routes/schedule_routes.py` `a045dad0` = `KTPInfrastructure:sites/lan-web/app/routes/schedule_routes.py` @ `592bb9d279` (full md5 `a045dad0ef3a0ef569cfc5526dea7afa`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/stations_routes.py` `f1a49411` = `KTPInfrastructure:sites/lan-web/app/routes/stations_routes.py` @ `592bb9d279` (full md5 `f1a49411ae5ab6716db4a117a49e2d6d`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/steam_routes.py` `0fccc63e` = `KTPInfrastructure:sites/lan-web/app/routes/steam_routes.py` @ `2aaebfa97c` (deployed 2026-12-14 by `provision/deploy-lan-web.sh` from `a3d385628f`, read the same day)
- `/opt/lan-web/app/routes/terms_routes.py` `1b2b4711` = `KTPInfrastructure:sites/lan-web/app/routes/terms_routes.py` @ `be38fb73cf` (full md5 `1b2b47111498930d1ab13dd6bc5b409b`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/routes/veto_routes.py` `1e19dc4c` = `KTPInfrastructure:sites/lan-web/app/routes/veto_routes.py` @ `be38fb73cf` (full md5 `1e19dc4c965c2fcb1555fc525300b39c`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/rules_text.py` `4cbff09e` = `KTPInfrastructure:sites/lan-web/app/rules_text.py` @ `7beb3ee022` (deployed 2026-12-22 06:10 ET by `provision/deploy-lan-web.sh` from `ca77394c78`, read 2026-12-22)
- `/opt/lan-web/app/schedule.py` `80215c3c` = `KTPInfrastructure:sites/lan-web/app/schedule.py` @ `ababfb8965` (full md5 `80215c3ce63084d56eed5dfe81310a62`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/security.py` `9609bd8e` = `KTPInfrastructure:sites/lan-web/app/security.py` @ `620e1c4a9b` (deployed 2026-12-14 by `provision/deploy-lan-web.sh` from `a3d385628f`, read the same day)
- `/opt/lan-web/app/seeding.py` `e3f2b78f` = `KTPInfrastructure:sites/lan-web/app/seeding.py` @ `a2a59d406e` (full md5 `e3f2b78f8b989f69f9dfe51be76f25b6`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/servers.py` `1668349d` = `KTPInfrastructure:sites/lan-web/app/servers.py` @ `592bb9d279` (new row; full md5 `1668349d8e362010f30c118331fd3ea3`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/sheet.py` `9b833f57` = `KTPInfrastructure:sites/lan-web/app/sheet.py` @ `f36b49e560` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/site_gate.py` `4bcb8c57` = `KTPInfrastructure:sites/lan-web/app/site_gate.py` @ `bb5a800cf2` (deployed 2026-12-21 17:52 ET by `provision/deploy-lan-web.sh` from `b2ea3cd24b`, read 2026-12-21)
- `/opt/lan-web/app/source_tags.py` `a2510561` = `KTPInfrastructure:sites/lan-web/app/source_tags.py` @ `a7e2164333` (deployed 2026-12-13 from `337dbd4246`, read 2026-12-13)
- `/opt/lan-web/app/sponsors.py` `466dc640` = `KTPInfrastructure:sites/lan-web/app/sponsors.py` @ `400fc02df7` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/standings.py` `9be24790` = `KTPInfrastructure:sites/lan-web/app/standings.py` @ `be38fb73cf` (full md5 `9be24790cb4d004fd8b7b542a2ab39c4`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/stat_awards.py` `dc23e018` = `KTPInfrastructure:sites/lan-web/app/stat_awards.py` @ `776e6d8ccd` (full md5 `dc23e0184ec7148b34433a6bc108a47e`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/app/stations.py` `cebf3059` = `KTPInfrastructure:sites/lan-web/app/stations.py` @ `592bb9d279` (full md5 `cebf3059e6cdbc0f45afcfd9866227bd`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/steam_openid.py` `c68f7ae4` = `KTPInfrastructure:sites/lan-web/app/steam_openid.py` @ `9f2b13d197` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/team_exit.py` `808292fc` = `KTPInfrastructure:sites/lan-web/app/team_exit.py` @ `08aafe5862` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/app/team_matches.py` `28fb2655` = `KTPInfrastructure:sites/lan-web/app/team_matches.py` @ `53949c35b2` (deployed 2026-12-22 06:10 ET by `provision/deploy-lan-web.sh` from `ca77394c78`, read 2026-12-22)
- `/opt/lan-web/app/templating.py` `d3eb6ae2` = `KTPInfrastructure:sites/lan-web/app/templating.py` @ `2230ebaadc` (full md5 `d3eb6ae293b76bfebb26ebd9554cfb55`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/app/terms.py` `781887b1` = `KTPInfrastructure:sites/lan-web/app/terms.py` @ `db7ddaddd2` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/uploads.py` `37ce51ce` = `KTPInfrastructure:sites/lan-web/app/uploads.py` @ `2ad0119394` (new row; deployed 2026-12-07 from `fb3ad2c859`, read 2026-12-07)
- `/opt/lan-web/app/veto.py` `d8cea009` = `KTPInfrastructure:sites/lan-web/app/veto.py` @ `f0aa6f2495` (deployed late 2026-12-12 ET from `5cb152d78c`, read the same night)
- `/opt/lan-web/app/weekend.py` `45507528` = `KTPInfrastructure:sites/lan-web/app/weekend.py` @ `2230ebaadc` (full md5 `45507528ed7c06e2449fd0e16e1ec446`; deployed 2026-12-28 12:32 ET, read 2027-01-01)
- `/opt/lan-web/migrate.py` `b35332b7` = `KTPInfrastructure:sites/lan-web/migrate.py` @ `a12be3e8f9`
- `/opt/lan-web/tools/backfill_thumbs.py` `79033be3` = `KTPInfrastructure:sites/lan-web/tools/backfill_thumbs.py` @ `a12be3e8f9`
- `/opt/lan-web/tools/build_lan_reports.py` `74fcf946` = `KTPInfrastructure:sites/lan-web/tools/build_lan_reports.py` @ `b74a3dce0f` (full md5 `74fcf946e6b8fe07931b21839f994c6a`; deployed 2026-12-28 01:57 ET, read 2027-01-01)
- `/opt/lan-web/tools/lan_admin.py` `a381527f` = `KTPInfrastructure:sites/lan-web/tools/lan_admin.py` @ `d8ed5e7383`
- `/opt/lan-web/tools/load_match_scoreboard.py` `de28030f` = `KTPInfrastructure:sites/lan-web/tools/load_match_scoreboard.py` @ `faf421c9c1` (deployed 2026-12-10, read 2026-12-11)
- `/opt/lan-web/tools/reset_for_event.py` `d0d54b9c` = `KTPInfrastructure:sites/lan-web/tools/reset_for_event.py` @ `7f40a0ba42` RETIRED (read 2026-12-06)
- `/opt/lan-web/tools/seed_awards.py` `001bed10` = `KTPInfrastructure:sites/lan-web/tools/seed_awards.py` @ `7f40a0ba42` (read 2026-12-06)
- `/opt/lan-web/tools/strip_photo_exif.py` `45d6d894` = `KTPInfrastructure:sites/lan-web/tools/strip_photo_exif.py` @ `c66ed1ee5f` (deployed 2026-12-17 18:57 ET by `provision/deploy-lan-web.sh` from `3081daffb2`, read 2026-12-17; new row)
- `/opt/support-web/app/a2s.py` `e5b7b5ab` = `KTPInfrastructure:services/support-poller/app/a2s.py` @ `be20af473a` (installed 2026-12-02)
- `/opt/support-web/app/hostname.py` `82766609` = `KTPInfrastructure:services/support-poller/app/hostname.py` @ `3e9e398e5d`
- `/opt/support-web/app/poller.py` `b0d0063a` = `KTPInfrastructure:services/support-poller/app/poller.py` @ `aaff71d112`
- `/opt/support-web/tools/run_poller.py` `f1f9d466` = `KTPInfrastructure:services/support-poller/tools/run_poller.py` @ `aaff71d112`
- `/usr/local/bin/amxx_version.py` `f8a34e00` = `KTPInfrastructure:scripts/amxx_version.py` @ `b224917862` (full md5 `f8a34e000e59cfc5a337f806ebaae65e`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/check-hltv-api-drift.py` `7e4840af` = `KTPInfrastructure:scripts/check-hltv-api-drift.py` @ `229b3c339f`
- `/usr/local/bin/hlstatsx-ingest-monitor.py` `feb12662` = `KTPInfrastructure:scripts/hlstatsx-ingest-monitor.py` @ `5964fdf986` (installed 2026-12-21 about 17:50 ET by `ktp-install` from `b2ea3cd24b`, read 2026-12-21)
- `/usr/local/bin/hltv-demo-renamer.py` `63096d0a` = `KTPInfrastructure:scripts/hltv-demo-renamer.py` @ `4da22aac7b` (installed 2026-12-10 12:41 ET by `ktp-install` from `a461f5e1b3`, read 2026-12-11)
- `/usr/local/bin/hltv-restart-all.sh` `976d7a7c` = `KTPInfrastructure:scripts/hltv-restart-all.sh` @ `0d56bb8235` (installed 2026-12-05, read 2026-12-06)
- `/usr/local/bin/ktp-ac-retention.sh` `4e143f3d` = `KTPInfrastructure:scripts/ktp-ac-retention.sh` @ `0a6ea7cd4a` (installed 2026-12-14 16:26 ET by `ktp-install` from `562575f854`, read the same day)
- `/usr/local/bin/ktp-alert-routing.sh` `b0a0dd5b` = `KTPInfrastructure:scripts/ktp-alert-routing.sh` @ `90bbe10713`
- `/usr/local/bin/ktp-backup-watchdog.sh` `2f022674` = `KTPInfrastructure:scripts/ktp-backup-watchdog.sh` @ `378333a881` (installed 2026-12-11 from `4506329c96` via ktp-install, read 2026-12-11)
- `/usr/local/bin/ktp-corpus-integrity-guard` `244671a3` = `KTPInfrastructure:scripts/ktp-corpus-integrity-guard.sh` @ `e293313d56`
- `/usr/local/bin/ktp-corpus-offsite.sh` `024385ce` = `KTPInfrastructure:scripts/ktp-corpus-offsite.sh` @ `061f221042`
- `/usr/local/bin/ktp-credential-carrier-purge.sh` `d61fab69` = `KTPInfrastructure:scripts/ktp-credential-carrier-purge.sh` @ `3d69fe2a3d` (installed 2026-12-10 16:23 ET by `ktp-install` from `5119e2ecd4`, read 2026-12-11)
- `/usr/local/bin/ktp-data-server-health.sh` `3e5f9000` = `KTPInfrastructure:scripts/ktp-data-server-health.sh` @ `67af1bee32` (full md5 `3e5f9000a9ce693575f24aa7b9a29158`; installed 2026-12-29 10:52 ET, read 2027-01-01)
- `/usr/local/bin/ktp-db-offsite.sh` `b17911a5` = `KTPInfrastructure:scripts/ktp-db-offsite.sh` @ `4a1fa4be92`
- `/usr/local/bin/ktp-demo-cleanup-auto.sh` `c497e819` = `KTPInfrastructure:scripts/ktp-demo-cleanup-auto.sh` @ `b5ed424b25` (installed 2026-12-05, read 2026-12-06)
- `/usr/local/bin/ktp-demo-offsite.sh` `7bfe04b2` = `KTPInfrastructure:scripts/ktp-demo-offsite.sh` @ `465c4e32dd`
- `/usr/local/bin/ktp-demo-publish.sh` `cb828ec5` = `KTPInfrastructure:scripts/ktp-demo-publish.sh` @ `0d56bb8235` (installed 2026-12-05, read 2026-12-06)
- `/usr/local/bin/ktp-demo-retention.sh` `84286a2e` = `KTPInfrastructure:scripts/ktp-demo-retention.sh` @ `3488de1acc`
- `/usr/local/bin/ktp-fastdl-indexes.py` `dadf4958` = `KTPInfrastructure:scripts/ktp-fastdl-indexes.py` @ `a1af7a3dbb` (installed 2026-12-14 14:59 ET by the CI install path from `711a254cb2`, read the same day)
- `/usr/local/bin/ktp-fastdl-prune-configs.sh` `1b2ba512` = `KTPInfrastructure:scripts/ktp-fastdl-prune-configs.sh` @ `e471b192dd`
- `/usr/local/bin/ktp-hitreg-score.sh` `94895481` = `KTPInfrastructure:scripts/ktp-hitreg-score.sh` @ `0d56bb8235` (installed 2026-12-05, read 2026-12-06)
- `/usr/local/bin/ktp-hltv-api-drift-guard` `e7671880` = `KTPInfrastructure:scripts/ktp-hltv-api-drift-guard.sh` @ `0d56bb8235` (installed 2026-12-05, read 2026-12-06)
- `/usr/local/bin/ktp-hltv-connection-ingest.py` `54b35fcf` = `KTPInfrastructure:scripts/ktp-hltv-connection-ingest.py` @ `ca6d4046de`
- `/usr/local/bin/ktp-hltv-correlate.py` `ae51ed0d` = `KTPInfrastructure:scripts/ktp-hltv-correlate.py` @ `ca6d4046de`
- `/usr/local/bin/ktp-hltv-liveness.sh` `a6eb2520` = `KTPInfrastructure:scripts/ktp-hltv-liveness.sh` @ `9aecea8752`
- `/usr/local/bin/ktp-hud-archive-retention.sh` `f2e31404` = `KTPInfrastructure:scripts/ktp-hud-archive-retention.sh` @ `7f142acc4d`
- `/usr/local/bin/ktp-install` `a378ead8` = `KTPInfrastructure:scripts/ktp-install` @ `16dc8e69cf` (installed 2026-12-22 06:08 ET by `ktp-install` from `ca77394c78`, read 2026-12-22)
- `/usr/local/bin/ktp-install-freshness.sh` `ebbad53d` = `KTPInfrastructure:scripts/ktp-install-freshness.sh` @ `16dc8e69cf` (installed 2026-12-22 06:08 ET by `ktp-install` from `ca77394c78`, read 2026-12-22)
- `/usr/local/bin/ktp-lan-traffic.py` `90fd5aab` = `KTPInfrastructure:scripts/ktp-lan-traffic.py` @ `fcdcec8df2` (installed 2026-12-14 13:06 ET by `ktp-install` from `a3d385628f`, read the same day)
- `/usr/local/bin/ktp-map-coefficients-refit.sh` `1e428f58` = `KTPInfrastructure:scripts/ktp-map-coefficients-refit.sh` @ `2fba159d6a`
- `/usr/local/bin/ktp-match-retention.py` `e9636385` = `KTPInfrastructure:scripts/ktp-match-retention.py` @ `930c5434a0`
- `/usr/local/bin/ktp-migrations-applied-check.sh` `879fee42` = `KTPInfrastructure:scripts/ktp-migrations-applied-check.sh` @ `7d7f2118f0`
- `/usr/local/bin/ktp-organize-hltv-demos.sh` `18050bf4` = `KTPInfrastructure:scripts/ktp-organize-hltv-demos.sh` @ `930c5434a0`
- `/usr/local/bin/ktp-pending-restarts.py` `21557d54` = `KTPInfrastructure:scripts/ktp-pending-restarts.py` @ `a719914f19` (installed 2026-12-14 13:06 ET by `ktp-install` from `a3d385628f`, read the same day)
- `/usr/local/bin/ktp-perf-rollup` `01eced80` = `KTPInfrastructure:scripts/ktp-perf-rollup.py` @ `be20af473a` (installed 2026-12-02)
- `/usr/local/bin/ktp-precache-audit` `0ec4859f` = `KTPInfrastructure:scripts/precache_audit.py` @ `be20af473a` (installed 2026-12-02)
- `/usr/local/bin/ktp-render-banlist.sh` `9e5c03aa` = `KTPInfrastructure:scripts/ktp-render-banlist.sh` @ `56246c59ce` (installed 2026-12-14 11:17 ET by `ktp-install` from `56246c59ce`, read the same day)
- `/usr/local/bin/ktp-restore-test.sh` `5da906c6` = `KTPInfrastructure:scripts/ktp-restore-test.sh` @ `e6646c7fa0`
- `/usr/local/bin/ktp-soak-verify` `41b4fdac` = `KTPInfrastructure:scripts/ktp-soak-verify.py` @ `c99b8c3924` (installed 2026-12-05, read 2026-12-06)
- `/usr/local/bin/ktp-spike-digest` `1a053588` = `KTPInfrastructure:scripts/ktp-spike-digest.py` @ `34ad51644c`
- `/usr/local/bin/ktp-stats-export.py` `2275dc80` = `KTPInfrastructure:scripts/ktp-stats-export.py` @ `9e18dcce68` (full md5 `2275dc804d885da541326d5a3973c90f`; installed 2026-12-27 17:33 ET, read 2027-01-01)
- `/usr/local/bin/ktp-systemd-alert` `fb0bd766` = `KTPInfrastructure:scripts/ktp-systemd-alert.py` @ `17d086b926` (installed 2026-12-02)
- `/usr/local/bin/ktp-tier2-heartbeat.sh` `37f74d5b` = `KTPInfrastructure:scripts/ktp-tier2-heartbeat.sh` @ `4824378014` (installed 2026-12-21 about 17:50 ET by `ktp-install` from `b2ea3cd24b`, read 2026-12-21)
- `/usr/local/bin/ktp-verify-deploy` `1dafa7bd` = `KTPInfrastructure:scripts/ktp-verify-deploy.py` @ `b224917862` (full md5 `1dafa7bd11173a905ad87a64b6bb6aa4`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/ktp_alert_routing.py` `4f34e4e5` = `KTPInfrastructure:scripts/ktp_alert_routing.py` @ `dd96b8b8c6` (installed 2026-12-11 21:47 ET by `ktp-install` from `4506329c96`, read 2026-12-13; new row)
- `/usr/local/bin/ktp_fleet_topology.py` `0f5f22a6` = `KTPInfrastructure:scripts/ktp_fleet_topology.py` @ `be20af473a` (new row; installed 2026-12-02)
- `/usr/local/bin/ktp_hostkeys.py` `6676f36d` = `KTPInfrastructure:scripts/ktp_hostkeys.py` @ `939d3f32b9` (installed 2026-12-06, mtime 19:28 ET; read 2026-12-07)
- `/usr/local/bin/ktp_script_freshness.py` `be882fbc` = `KTPInfrastructure:scripts/ktp_script_freshness.py` @ `b09e00ed72`
- `/usr/local/bin/own_weapon_kills.py` `0f35b21a` = `KTPInfrastructure:scripts/own_weapon_kills.py` @ `d2a8f1f4dc`
- `/usr/local/bin/verify-hltv-demo-renamer.sh` `4049bbba` = `KTPInfrastructure:scripts/verify-hltv-demo-renamer.sh` @ `a26727c372`
- `/usr/local/bin/voice_taunts.py` `fb6aa2b1` = `KTPInfrastructure:scripts/voice_taunts.py` @ `d3cc62f3da`
- `/usr/local/sbin/ktp-ci-install` `2ed8b6de` = `KTPInfrastructure:scripts/ktp-ci-install` @ `ac4323bb29`
- `/usr/sbin/policy-rc.d` `29230332` = `KTPInfrastructure:ops/data-server/policy-rc.d/policy-rc.d` @ `b01411c52b` (installed 2026-12-11 21:47 ET by `ktp-install` from `4506329c96`, read 2026-12-13; new row)

</details>

**Retired: dead code on the box.** The support web app was never fielded and its
source left this repo on 2026-12-02. Its installed modules are still under
`/opt/support-web/app`, unimported by the poller. Each row keeps the pin that
proves what those bytes were, and carries `RETIRED` so the checker verifies the
md5 against that pin without asking for a source that no longer exists.

- `/opt/support-web/app/config.py` `227367bc` = `KTPInfrastructure:sites/support-web/app/config.py` @ `558ee0db3d` RETIRED
- `/opt/support-web/app/main.py` `a46ca9f6` = `KTPInfrastructure:sites/support-web/app/main.py` @ `558ee0db3d` RETIRED
- `/opt/support-web/app/relay.py` `f3258127` = `KTPInfrastructure:sites/support-web/app/relay.py` @ `871d2365ae` RETIRED
- `/opt/support-web/app/reports.py` `dd91445d` = `KTPInfrastructure:sites/support-web/app/reports.py` @ `d194750f71` RETIRED
- `/opt/support-web/app/season.py` `73c1c827` = `KTPInfrastructure:sites/support-web/app/season.py` @ `dbed070332` RETIRED
- `/opt/support-web/app/status.py` `c833f872` = `KTPInfrastructure:sites/support-web/app/status.py` @ `871d2365ae` RETIRED
- `/opt/support-web/app/store.py` `ea9ca3dc` = `KTPInfrastructure:sites/support-web/app/store.py` @ `c43aece1b7` RETIRED
- `/opt/support-web/app/tickets.py` `b2f3f427` = `KTPInfrastructure:sites/support-web/app/tickets.py` @ `871d2365ae` RETIRED
- `/opt/support-web/app/tiers.py` `f82b4cea` = `KTPInfrastructure:sites/support-web/app/tiers.py` @ `558ee0db3d` RETIRED

**Retired: the data-server kernel-reboot pair.** Deleted from this repo on 2026-12-02 as a
spent one-shot (it pins one kernel version). Both files are still in `/usr/local/bin` with
`ktp-kernel-reboot.timer` disabled and both units inactive, so nothing runs them.

- `/usr/local/bin/ktp-post-reboot-verify.sh` `9fdebeab` = `KTPInfrastructure:scripts/ktp-post-reboot-verify.sh` @ `1545ceac6f` RETIRED
- `/usr/local/bin/ktp-scheduled-kernel-reboot.sh` `5a082272` = `KTPInfrastructure:scripts/ktp-scheduled-kernel-reboot.sh` @ `90bbe10713` RETIRED

Plus 35 live files from private repos, each matching a commit in its repo.

## Atlanta

GENERATED 1, TEMPLATED 1, MATCH 5, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `f7fe55f8` | MATCH | `KTPInfrastructure:ops/rc-local/atlanta/rc.local` @ `8d8fdccf21` | full md5 `f7fe55f8d489986412233664af6cf3f7`; root 755; same bytes as New York; missed on 2026-09-11, see the update note |
| `/usr/local/bin/ktp-apply-chrt.sh` | `59a4efaf` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in; regenerated 2026-12-05, md5 read 2026-12-06 |
| `/home/dodserver/ktp-scheduled-restart.sh` | `9df078f7` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `ffcd05c66d` | full md5 `9df078f7442bc7af3d9c94ec006aea00`, the same on all five; installed 2026-12-29 03:47 ET by `deploy-restart-script.py`; read 2027-01-01 |

<details><summary>4 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/home/dodserver/ktp-verify-post-swap.sh` `235e4a16` = `KTPInfrastructure:scripts/ktp-verify-post-swap.sh` @ `ffcd05c66d` (new row; full md5 `235e4a160e4d3715ff2b0c2fb838974a`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/ktp-report-core` `17e88941` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `3726204ef2` (installed 2026-12-05, read 2026-12-06)

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## Dallas

GENERATED 1, TEMPLATED 1, MATCH 5, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `f7fe55f8` | MATCH | `KTPInfrastructure:ops/rc-local/dallas/rc.local` @ `8d8fdccf21` | full md5 `f7fe55f8d489986412233664af6cf3f7`; root 755; same bytes as New York; missed on 2026-09-11, see the update note |
| `/usr/local/bin/ktp-apply-chrt.sh` | `59a4efaf` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in; regenerated 2026-12-05, md5 read 2026-12-06 |
| `/home/dodserver/ktp-scheduled-restart.sh` | `9df078f7` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `ffcd05c66d` | full md5 `9df078f7442bc7af3d9c94ec006aea00`, the same on all five; installed 2026-12-29 03:47 ET by `deploy-restart-script.py`; read 2027-01-01 |

<details><summary>4 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/home/dodserver/ktp-verify-post-swap.sh` `235e4a16` = `KTPInfrastructure:scripts/ktp-verify-post-swap.sh` @ `ffcd05c66d` (new row; full md5 `235e4a160e4d3715ff2b0c2fb838974a`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/ktp-report-core` `17e88941` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `3726204ef2` (installed 2026-12-05, read 2026-12-06)

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## Denver

GENERATED 1, TEMPLATED 1, MATCH 5, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `5384a5b8` | MATCH | `KTPInfrastructure:ops/rc-local/denver/rc.local` @ `8d8fdccf21` | full md5 `5384a5b81c13cc79feb957b3a7a70069`; root 755; differs from Atlanta/Dallas/New York only in the NIC name (`enp2s0f0`) |
| `/usr/local/bin/ktp-apply-chrt.sh` | `59a4efaf` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in; regenerated 2026-12-05, md5 read 2026-12-06 |
| `/home/dodserver/ktp-scheduled-restart.sh` | `9df078f7` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `ffcd05c66d` | full md5 `9df078f7442bc7af3d9c94ec006aea00`, the same on all five; installed 2026-12-29 03:48 ET by `deploy-restart-script.py`; read 2027-01-01 |

<details><summary>4 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/home/dodserver/ktp-verify-post-swap.sh` `235e4a16` = `KTPInfrastructure:scripts/ktp-verify-post-swap.sh` @ `ffcd05c66d` (new row; full md5 `235e4a160e4d3715ff2b0c2fb838974a`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/ktp-report-core` `17e88941` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `3726204ef2` (installed 2026-12-05, read 2026-12-06)

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## New York

GENERATED 1, TEMPLATED 1, MATCH 5, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `f7fe55f8` | MATCH | `KTPInfrastructure:ops/rc-local/newyork/rc.local` @ `8d8fdccf21` | full md5 `f7fe55f8d489986412233664af6cf3f7`; root 755; same bytes as Atlanta and Dallas |
| `/usr/local/bin/ktp-apply-chrt.sh` | `59a4efaf` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in; regenerated 2026-12-05, md5 read 2026-12-06 |
| `/home/dodserver/ktp-scheduled-restart.sh` | `9df078f7` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `ffcd05c66d` | full md5 `9df078f7442bc7af3d9c94ec006aea00`, the same on all five; installed 2026-12-29 03:48 ET by `deploy-restart-script.py`; read 2027-01-01 |

<details><summary>4 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/home/dodserver/ktp-verify-post-swap.sh` `235e4a16` = `KTPInfrastructure:scripts/ktp-verify-post-swap.sh` @ `ffcd05c66d` (new row; full md5 `235e4a160e4d3715ff2b0c2fb838974a`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/ktp-report-core` `17e88941` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `3726204ef2` (installed 2026-12-05, read 2026-12-06)

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## Chicago

GENERATED 1, TEMPLATED 1, MATCH 5, THIRD-PARTY 8.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `73286230` | MATCH | `KTPInfrastructure:ops/rc-local/chicago/rc.local` @ `8d8fdccf21` | full md5 `73286230706f9107f6ce1017005532c5`; root 755; the older `provision-gameserver.sh` layout plus appended `eth0` lines; no IRQ affinity block |
| `/usr/local/bin/ktp-apply-chrt.sh` | `ecc6e253` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in; regenerated 2026-12-05 with `--chicago`, md5 read 2026-12-06 |
| `/home/dodserver/ktp-scheduled-restart.sh` | `9df078f7` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `ffcd05c66d` | full md5 `9df078f7442bc7af3d9c94ec006aea00`, the same on all five; installed 2026-12-29 03:48 ET by `deploy-restart-script.py`; read 2027-01-01 |

<details><summary>4 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/home/dodserver/ktp-verify-post-swap.sh` `235e4a16` = `KTPInfrastructure:scripts/ktp-verify-post-swap.sh` @ `ffcd05c66d` (new row; full md5 `235e4a160e4d3715ff2b0c2fb838974a`; installed 2026-12-29 03:47 ET, read 2027-01-01)
- `/usr/local/bin/ktp-report-core` `17e88941` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `3726204ef2` (installed 2026-12-05, read 2026-12-06)

</details>

LinuxGSM: 8 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).


## hltv-api drift — the box is BEHIND the example, not ahead

✅ **Closed 2026-12-01.** `/home/hltvserver/hltv-api.py` was reinstalled from `scripts/hltv-api.py.example`
at `main`: a per-line md5 compare on 2026-12-02 found the same 449 lines with only the key line different.
It was reinstalled again on 2026-12-02 from `2a2677e010` (the dual-key window, #975); see the row above.
The rest of this section is the 2026-09-15 finding, kept as history.

Measured 2026-09-15, read-only, with `scripts/check-hltv-api-drift.py` run on the data server against
`/home/hltvserver/hltv-api.py` (the file `hltv-api.service` actually execs — `ExecStart=/usr/bin/python3
/home/hltvserver/hltv-api.py`; there is no copy under `/usr/local/bin` or `/opt`, and a grep there returns
nothing and reads as "gone").

The example and the installed file diverge in **both** directions, which is why neither is simply stale:

- **The example is ahead on code.** v2.3 (2026-07-07) added `import sys` and a fail-fast that refuses to
  start on an empty key. The installed file does not have it. That guard has never been deployed.
- **The installed file is ahead on one comment** — the 2026-08-08 dual-key-close note — and is otherwise
  the v2.2 body with looser line wrapping. Its startup banner still prints `v2.2`.
- Everything else in the 243-line diff is comment and formatting churn. `hmac.compare_digest` is present
  on **both** sides, so the timing-safe compare is deployed.

⚠️ **The missing fail-fast is latent, not live.** The installed file assigns a non-empty `AUTH_KEY`
inline, so there is no empty key for it to fail open on today. The exposure is that the guard which makes
that safe by construction is absent — a future rotation that blanks the line, or a move to
`HLTV_API_KEY` with the env var unset, gets an API that authenticates any request with a missing header
on a `0.0.0.0` bind. Closing it means installing the v2.3 body and `systemctl restart hltv-api`, which is
the operator's call: `hltv-restart-all.sh` does **not** restart `hltv-api`.

⚠️ **The restart is a timing decision, not a technical one.** A mistimed `hltv-api` restart loses a demo
**permanently** — 1,568 API requests were measured in a 15-minute window with demos landing continuously.
There are three ways to do it: a session watches for a real lull and fires unattended; the operator accepts
the risk now; or it goes at 03:00 ET. ⚠️ **But `hltv-restart-all.sh` does not touch `hltv-api`, so "riding
03:00" still means someone runs the restart by hand at 03:00.** It is safe to leave indefinitely: the
missing guard is latent hardening, and a staged copy persists until someone acts.

**Verification controls used, so the "no leak" result means something.** The 32-character `AUTH_KEY`
value was extracted from the live file and counted: 1 occurrence in the file (the control is alive) and
**0** in the checker's 11,789 bytes of output. A nonsense token counted 0 in both. `grep -c AUTH_KEY` on
the live file returned 2.
