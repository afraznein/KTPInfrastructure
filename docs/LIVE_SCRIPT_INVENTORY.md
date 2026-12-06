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

## ktp-backup.sh: how the box differs from the example

`/opt/ktp-backup.sh` is a hand-edited descendant of the 2026-08 example, not a filled copy of the
current one, so its row reads DRIFT. Compared without printing the file (pattern counts and per-line
md5s against every version of the example), it does what the example does in every way the watchdog
and restore test depend on:

- the same three databases, one `mysqldump` per database, `--defaults-extra-file` first, then
  `--no-tablespaces --single-transaction --quick` (the last two added by hand on 2026-12-01), and no
  `--databases`;
- `set -uo pipefail`, the 1024-byte size floor, the retention prune only after every dump passed, and
  the heartbeat at `/var/lib/ktp-backup-lastrun` written only on success (by redirecting `date` into it,
  where the example uses `touch`; the watchdog reads the mtime either way);
- a comment that once quoted a retired password now reads `<redacted>`.

Where it differs: a failure exits **1**, not 2, and deletes only the dump that failed rather than every
dump written in that run (no prune runs, so nothing good is lost); the `KTP_BACKUP_*` environment
overrides are absent; and the header comments are the older wording. The example is the intended
script. Installing it as `/opt/ktp-backup.sh` (keep mode 755; `/root/.ktp-backup.my.cnf` already
exists) would close this row as TEMPLATED; that install is the operator's act.

## Data server

DRIFT 1, TEMPLATED 1, EXTERNAL 5, MATCH 138 (11 of them RETIRED).

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/usr/local/bin/ktp-fleet-audit.sh` | `b887c510` | MATCH | `KTPInfrastructure:scripts/ktp-fleet-audit.sh` @ `b38f4b6c1d` | full md5 `b887c5102c64bba5c577c40dd9c662b1`; installed by `ktp-install` 2026-12-01, which ended the DRIFT row this replaced (an em-dash double-encoded in transit) |
| `/opt/ktp-tier2-runner/curl_smoke.py` | `4f688004` | MATCH | `KTPInfrastructure:scripts/curl_smoke.py` @ `59ad3f93d2` | full md5 `4f688004d8c070e8d589ead2703446ae`; root 644; imports `tests.smoke.rcon` from the runner's `_work` checkout |
| `/usr/local/bin/ktp-identity-reconcile-fetch.sh` | `ad9a5f53` | MATCH | `KTPInfrastructure:scripts/ktp-identity-reconcile-fetch.sh` @ `8d8fdccf21` | full md5 `ad9a5f53f2d134aad40448ec7735e70c`; root 750; its unit files are versioned in a private repo; reads `GH_TOKEN` from the unit's EnvironmentFile |
| `/home/hltvserver/hltv-api.py` | `8d3f5b04` | TEMPLATED | `KTPInfrastructure:scripts/hltv-api.py.example` @ `2a2677e010` | SUPERSEDED: the example now refuses port 27044, reports a failed `journalctl` as an error and line-buffers its log; install owed. Full md5 `8d3f5b0410dd388f9a3c1ae540a15e92`; installed 2026-12-02 15:42:51 ET by `ktp-install --template` from `2a2677e010` (the box's install ledger), which carries the dual-key window and actor logging (#975). Filled, so the md5 differs from the blob: the live key line replaces the template's. Holds a live `AUTH_KEY`, so it can never be tracked verbatim; `scripts/check-hltv-api-drift.py` is how the two get compared. See § hltv-api drift. |
| `/opt/ktp-backup.sh` | `b651bce9` | DRIFT | `KTPInfrastructure:scripts/ktp-backup.sh.example` | full md5 `b651bce92455413d31207943f0a11a10`, hand-edited 2026-12-01. See § ktp-backup.sh: how the box differs from the example. |
| `/opt/hlstatsx/scripts/hlstats-awards.pl` | `c2c1f750` | EXTERNAL | — | upstream HLstatsX:CE, not carried in KTPHLStatsX |
| `/opt/hlstatsx/scripts/hlstats-resolve.pl` | `a2d98cd3` | EXTERNAL | — | upstream HLstatsX:CE, not carried in KTPHLStatsX |
| `/opt/hlstatsx/scripts/proxy-daemon.pl` | `7bc0f6c3` | EXTERNAL | — | upstream HLstatsX:CE, not carried in KTPHLStatsX |
| `/opt/hud-observer/backend/src/app.ts` | `93f7d7d6` | EXTERNAL | — | KTPHudObserver, maintained upstream by a collaborator; md5 re-read 2026-12-02 (was `b8e5e0c3`), not compared with upstream since |
| `/opt/ktp-tier2-runner/actions-runner/runsvc.sh` | `54a82414` | EXTERNAL | — | GitHub Actions runner; md5 re-read 2026-12-02 (was `aa5d79f1`) |
| `/opt/hlstatsx/scripts/selftest-getproperties.pl` | `ef4e9542` | MATCH | `KTPHLStatsX:scripts/selftest-getproperties.pl` @ `7ca69892b4` | an older version than the repo's tip |
| `/usr/local/bin/ktp-tier2-stack-drift.py` | `a7e12155` | MATCH | `KTPInfrastructure:scripts/ktp-tier2-stack-drift.py` @ `d8ed5e7383` | reinstalled 2026-12-02 with #966 (pinned host keys); SUPERSEDED by #984's source change until the next reinstall and host read |

<details><summary>87 files match the tip of their source</summary>

- `/etc/needrestart/conf.d/50-ktp-no-auto-restart.conf` `8518a2da` = `KTPInfrastructure:ops/data-server/needrestart/conf.d/50-ktp-no-auto-restart.conf` @ `fe293f20db`
- `/home/hltvserver/hltv-wrapper.sh` `26f31b0a` = `KTPInfrastructure:scripts/hltv-wrapper.sh` @ `5df1d26d2a`
- `/opt/hlstatsx/scripts/hlstats.pl` `747a8d10` = `KTPHLStatsX:scripts/hlstats.pl` @ `81f7790b4e`
- `/opt/lan-web/app/admin_audit.py` `18ccbfb7` = `KTPInfrastructure:sites/lan-web/app/admin_audit.py` @ `2091ed89eb` SUPERSEDED by #1018's source change until the next install and host read
- `/opt/lan-web/app/audit.py` `829ac05c` = `KTPInfrastructure:sites/lan-web/app/audit.py` @ `3ecfc780f5` (read 2026-12-02) SUPERSEDED by #1015's source change until the next install and host read
- `/opt/lan-web/app/auth.py` `9b1f81f6` = `KTPInfrastructure:sites/lan-web/app/auth.py` @ `a12be3e8f9` SUPERSEDED by #992's source change until the next install and host read
- `/opt/lan-web/app/awards.py` `c74f11bc` = `KTPInfrastructure:sites/lan-web/app/awards.py` @ `a12be3e8f9` SUPERSEDED by #992's source change until the next install and host read
- `/opt/lan-web/app/bracket.py` `eb6086a5` = `KTPInfrastructure:sites/lan-web/app/bracket.py` @ `3ecfc780f5` (read 2026-12-02) SUPERSEDED by #1012's source change until the next install and host read
- `/opt/lan-web/app/common.py` `398d527c` = `KTPInfrastructure:sites/lan-web/app/common.py` @ `f36b49e560` SUPERSEDED by #985's source change until the next install and host read
- `/opt/lan-web/app/config.py` `bacb0a4f` = `KTPInfrastructure:sites/lan-web/app/config.py` @ `62c03e2cd8` SUPERSEDED by #985's source change until the next install and host read
- `/opt/lan-web/app/db.py` `4886535f` = `KTPInfrastructure:sites/lan-web/app/db.py` @ `5cc14ecdc0`
- `/opt/lan-web/app/demos.py` `bdeae8b8` = `KTPInfrastructure:sites/lan-web/app/demos.py` @ `a12be3e8f9` SUPERSEDED by #1018's source change until the next install and host read
- `/opt/lan-web/app/ics.py` `e24c292d` = `KTPInfrastructure:sites/lan-web/app/ics.py` @ `a12be3e8f9` SUPERSEDED by #1039's source change until the next install and host read
- `/opt/lan-web/app/main.py` `25961c2e` = `KTPInfrastructure:sites/lan-web/app/main.py` @ `2091ed89eb` SUPERSEDED by #993's source change until the next install and host read
- `/opt/lan-web/app/mapskip.py` `7a635947` = `KTPInfrastructure:sites/lan-web/app/mapskip.py` @ `a12be3e8f9` SUPERSEDED by #989's source change until the next install and host read
- `/opt/lan-web/app/match_slugs.py` `ff3a4125` = `KTPInfrastructure:sites/lan-web/app/match_slugs.py` @ `a12be3e8f9`
- `/opt/lan-web/app/match_stats.py` `e9e9648d` = `KTPInfrastructure:sites/lan-web/app/match_stats.py` @ `a12be3e8f9`
- `/opt/lan-web/app/notify.py` `907b8a3d` = `KTPInfrastructure:sites/lan-web/app/notify.py` @ `a509391f29` SUPERSEDED by #1018's source change until the next install and host read
- `/opt/lan-web/app/parse.py` `71f46795` = `KTPInfrastructure:sites/lan-web/app/parse.py` @ `a12be3e8f9`
- `/opt/lan-web/app/photos.py` `94704e4a` = `KTPInfrastructure:sites/lan-web/app/photos.py` @ `99ed0a1353`
- `/opt/lan-web/app/placements.py` `bd103845` = `KTPInfrastructure:sites/lan-web/app/placements.py` @ `a12be3e8f9`
- `/opt/lan-web/app/schedule.py` `d6865e14` = `KTPInfrastructure:sites/lan-web/app/schedule.py` @ `d8ed5e7383` SUPERSEDED by #1012's source change until the next install and host read
- `/opt/lan-web/app/seeding.py` `9ec7058f` = `KTPInfrastructure:sites/lan-web/app/seeding.py` @ `d8ed5e7383` SUPERSEDED by #989's source change until the next install and host read
- `/opt/lan-web/app/site_gate.py` `bb2b4b00` = `KTPInfrastructure:sites/lan-web/app/site_gate.py` @ `d8ed5e7383`
- `/opt/lan-web/app/standings.py` `c7760a21` = `KTPInfrastructure:sites/lan-web/app/standings.py` @ `a12be3e8f9` SUPERSEDED by #1012's source change until the next install and host read
- `/opt/lan-web/app/stat_awards.py` `9f223b0f` = `KTPInfrastructure:sites/lan-web/app/stat_awards.py` @ `a12be3e8f9`
- `/opt/lan-web/app/stations.py` `e09ec9e0` = `KTPInfrastructure:sites/lan-web/app/stations.py` @ `a12be3e8f9` SUPERSEDED by #1041's source change until the next install and host read
- `/opt/lan-web/app/templating.py` `53131106` = `KTPInfrastructure:sites/lan-web/app/templating.py` @ `62c03e2cd8` SUPERSEDED by #985's source change until the next install and host read
- `/opt/lan-web/app/veto.py` `7b5b43b2` = `KTPInfrastructure:sites/lan-web/app/veto.py` @ `a12be3e8f9` SUPERSEDED by #1015's source change until the next install and host read
- `/opt/lan-web/migrate.py` `b35332b7` = `KTPInfrastructure:sites/lan-web/migrate.py` @ `a12be3e8f9`
- `/opt/lan-web/tools/backfill_thumbs.py` `79033be3` = `KTPInfrastructure:sites/lan-web/tools/backfill_thumbs.py` @ `a12be3e8f9`
- `/opt/lan-web/tools/lan_admin.py` `a381527f` = `KTPInfrastructure:sites/lan-web/tools/lan_admin.py` @ `d8ed5e7383`
- `/opt/lan-web/tools/load_match_scoreboard.py` `5e7f98c0` = `KTPInfrastructure:sites/lan-web/tools/load_match_scoreboard.py` @ `a12be3e8f9` SUPERSEDED by #1017's source change until the next install and host read
- `/opt/lan-web/tools/reset_for_event.py` `36a75c66` = `KTPInfrastructure:sites/lan-web/tools/reset_for_event.py` @ `d8ed5e7383` SUPERSEDED by #1010's source change until the next install and host read
- `/opt/lan-web/tools/seed_awards.py` `f50f1f3a` = `KTPInfrastructure:sites/lan-web/tools/seed_awards.py` @ `a12be3e8f9` SUPERSEDED by #1041's source change until the next install and host read
- `/opt/support-web/app/a2s.py` `e5b7b5ab` = `KTPInfrastructure:services/support-poller/app/a2s.py` @ `be20af473a` (installed 2026-12-02)
- `/opt/support-web/app/hostname.py` `82766609` = `KTPInfrastructure:services/support-poller/app/hostname.py` @ `3e9e398e5d`
- `/opt/support-web/app/poller.py` `b0d0063a` = `KTPInfrastructure:services/support-poller/app/poller.py` @ `aaff71d112`
- `/opt/support-web/tools/run_poller.py` `f1f9d466` = `KTPInfrastructure:services/support-poller/tools/run_poller.py` @ `aaff71d112`
- `/usr/local/bin/amxx_version.py` `14ab2761` = `KTPInfrastructure:scripts/amxx_version.py` @ `fb5615d5a4`
- `/usr/local/bin/check-hltv-api-drift.py` `7e4840af` = `KTPInfrastructure:scripts/check-hltv-api-drift.py` @ `229b3c339f`
- `/usr/local/bin/hlstatsx-ingest-monitor.py` `4227fc71` = `KTPInfrastructure:scripts/hlstatsx-ingest-monitor.py` @ `5839a4c8f6` SUPERSEDED by #1042's source change until the next install and host read
- `/usr/local/bin/hltv-demo-renamer.py` `011d5321` = `KTPInfrastructure:scripts/hltv-demo-renamer.py` @ `be20af473a` (installed 2026-12-02) SUPERSEDED by the catch-up walk (oldest_unread_log) and the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/hltv-restart-all.sh` `52be014d` = `KTPInfrastructure:scripts/hltv-restart-all.sh` @ `17d086b926` (installed 2026-12-02) SUPERSEDED by the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/ktp-ac-retention.sh` `60fcce03` = `KTPInfrastructure:scripts/ktp-ac-retention.sh` @ `a5c4e80988` SUPERSEDED by the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/ktp-alert-routing.sh` `b0a0dd5b` = `KTPInfrastructure:scripts/ktp-alert-routing.sh` @ `90bbe10713`
- `/usr/local/bin/ktp-backup-watchdog.sh` `f573d393` = `KTPInfrastructure:scripts/ktp-backup-watchdog.sh` @ `fe293f20db` SUPERSEDED by the config-archive and empty-offsite-target legs until the next install and host read
- `/usr/local/bin/ktp-corpus-integrity-guard` `244671a3` = `KTPInfrastructure:scripts/ktp-corpus-integrity-guard.sh` @ `e293313d56`
- `/usr/local/bin/ktp-corpus-offsite.sh` `024385ce` = `KTPInfrastructure:scripts/ktp-corpus-offsite.sh` @ `061f221042`
- `/usr/local/bin/ktp-credential-carrier-purge.sh` `11bcd4a9` = `KTPInfrastructure:scripts/ktp-credential-carrier-purge.sh` @ `ebd41aa29a` — SUPERSEDED by the CTIME_DAYS copy-age fix (INF-B-B17) until reinstalled and re-read on the host
- `/usr/local/bin/ktp-data-server-health.sh` `c136a8aa` = `KTPInfrastructure:scripts/ktp-data-server-health.sh` @ `b62a0af26e` (installed 2026-12-02) — SUPERSEDED by the per-endpoint aggregator staleness leg (PA-M04) until reinstalled and re-read on the host
- `/usr/local/bin/ktp-db-offsite.sh` `b17911a5` = `KTPInfrastructure:scripts/ktp-db-offsite.sh` @ `4a1fa4be92`
- `/usr/local/bin/ktp-demo-cleanup-auto.sh` `f8de2a81` = `KTPInfrastructure:scripts/ktp-demo-cleanup-auto.sh` @ `930c5434a0` SUPERSEDED by the oldest_unread_log hold and the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/ktp-demo-offsite.sh` `7bfe04b2` = `KTPInfrastructure:scripts/ktp-demo-offsite.sh` @ `465c4e32dd`
- `/usr/local/bin/ktp-demo-publish.sh` `becb73ea` = `KTPInfrastructure:scripts/ktp-demo-publish.sh` @ `90308cfe6d` SUPERSEDED by the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/ktp-demo-retention.sh` `84286a2e` = `KTPInfrastructure:scripts/ktp-demo-retention.sh` @ `3488de1acc`
- `/usr/local/bin/ktp-fastdl-indexes.py` `e1588840` = `KTPInfrastructure:scripts/ktp-fastdl-indexes.py` @ `b2fc748ab1`
- `/usr/local/bin/ktp-fastdl-prune-configs.sh` `1b2ba512` = `KTPInfrastructure:scripts/ktp-fastdl-prune-configs.sh` @ `e471b192dd`
- `/usr/local/bin/ktp-hitreg-score.sh` `ce6a52ae` = `KTPInfrastructure:scripts/ktp-hitreg-score.sh` @ `df8706b38b` SUPERSEDED by the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/ktp-hltv-api-drift-guard` `d17c424f` = `KTPInfrastructure:scripts/ktp-hltv-api-drift-guard.sh` @ `762610601f` SUPERSEDED by the data-server-scripts-pass2 source change until the next install and host read
- `/usr/local/bin/ktp-hltv-connection-ingest.py` `54b35fcf` = `KTPInfrastructure:scripts/ktp-hltv-connection-ingest.py` @ `ca6d4046de`
- `/usr/local/bin/ktp-hltv-correlate.py` `ae51ed0d` = `KTPInfrastructure:scripts/ktp-hltv-correlate.py` @ `ca6d4046de`
- `/usr/local/bin/ktp-hltv-liveness.sh` `a6eb2520` = `KTPInfrastructure:scripts/ktp-hltv-liveness.sh` @ `9aecea8752`
- `/usr/local/bin/ktp-hud-archive-retention.sh` `f2e31404` = `KTPInfrastructure:scripts/ktp-hud-archive-retention.sh` @ `7f142acc4d`
- `/usr/local/bin/ktp-install` `0cb2279f` = `KTPInfrastructure:scripts/ktp-install` @ `f4ded9314a`
- `/usr/local/bin/ktp-install-freshness.sh` `707b556b` = `KTPInfrastructure:scripts/ktp-install-freshness.sh` @ `f3a31fad5c` SUPERSEDED by the failed-post exit change until the next install and host read
- `/usr/local/bin/ktp-map-coefficients-refit.sh` `1e428f58` = `KTPInfrastructure:scripts/ktp-map-coefficients-refit.sh` @ `2fba159d6a`
- `/usr/local/bin/ktp-match-retention.py` `e9636385` = `KTPInfrastructure:scripts/ktp-match-retention.py` @ `930c5434a0`
- `/usr/local/bin/ktp-migrations-applied-check.sh` `879fee42` = `KTPInfrastructure:scripts/ktp-migrations-applied-check.sh` @ `7d7f2118f0`
- `/usr/local/bin/ktp-organize-hltv-demos.sh` `18050bf4` = `KTPInfrastructure:scripts/ktp-organize-hltv-demos.sh` @ `930c5434a0`
- `/usr/local/bin/ktp-perf-rollup` `01eced80` = `KTPInfrastructure:scripts/ktp-perf-rollup.py` @ `be20af473a` (installed 2026-12-02)
- `/usr/local/bin/ktp-precache-audit` `0ec4859f` = `KTPInfrastructure:scripts/precache_audit.py` @ `be20af473a` (installed 2026-12-02)
- `/usr/local/bin/ktp-render-banlist.sh` `0a642cd3` = `KTPInfrastructure:scripts/ktp-render-banlist.sh` @ `74310c25e0` — SUPERSEDED by the small-drop allowance in the shrink floor (INF-A-B53) until reinstalled and re-read on the host
- `/usr/local/bin/ktp-restore-test.sh` `5da906c6` = `KTPInfrastructure:scripts/ktp-restore-test.sh` @ `e6646c7fa0`
- `/usr/local/bin/ktp-soak-verify` `77d9ab74` = `KTPInfrastructure:scripts/ktp-soak-verify.py` @ `49077bb460` SUPERSEDED by the partial-rcon RED and first-stage count changes until reinstalled and re-read on the host
- `/usr/local/bin/ktp-spike-digest` `1a053588` = `KTPInfrastructure:scripts/ktp-spike-digest.py` @ `34ad51644c`
- `/usr/local/bin/ktp-stats-export.py` `728a1374` = `KTPInfrastructure:scripts/ktp-stats-export.py` @ `75a595e423` SUPERSEDED by #1016's source change until the next install and host read
- `/usr/local/bin/ktp-systemd-alert` `fb0bd766` = `KTPInfrastructure:scripts/ktp-systemd-alert.py` @ `17d086b926` (installed 2026-12-02)
- `/usr/local/bin/ktp-tier2-heartbeat.sh` `921c4389` = `KTPInfrastructure:scripts/ktp-tier2-heartbeat.sh` @ `fce44f05f1`
- `/usr/local/bin/ktp-verify-deploy` `4d0d0759` = `KTPInfrastructure:scripts/ktp-verify-deploy.py` @ `be20af473a` (installed 2026-12-02)
- `/usr/local/bin/ktp_fleet_topology.py` `0f5f22a6` = `KTPInfrastructure:scripts/ktp_fleet_topology.py` @ `be20af473a` (new row; installed 2026-12-02)
- `/usr/local/bin/ktp_hostkeys.py` `b80a1051` = `KTPInfrastructure:scripts/ktp_hostkeys.py` @ `d8ed5e7383` SUPERSEDED by the INF-A-B10 reject-default source change until the next install and host read
- `/usr/local/bin/ktp_script_freshness.py` `be882fbc` = `KTPInfrastructure:scripts/ktp_script_freshness.py` @ `b09e00ed72`
- `/usr/local/bin/own_weapon_kills.py` `0f35b21a` = `KTPInfrastructure:scripts/own_weapon_kills.py` @ `d2a8f1f4dc`
- `/usr/local/bin/verify-hltv-demo-renamer.sh` `4049bbba` = `KTPInfrastructure:scripts/verify-hltv-demo-renamer.sh` @ `a26727c372`
- `/usr/local/bin/voice_taunts.py` `fb6aa2b1` = `KTPInfrastructure:scripts/voice_taunts.py` @ `d3cc62f3da`
- `/usr/local/sbin/ktp-ci-install` `2ed8b6de` = `KTPInfrastructure:scripts/ktp-ci-install` @ `ac4323bb29`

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

GENERATED 1, TEMPLATED 1, MATCH 4, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `f7fe55f8` | MATCH | `KTPInfrastructure:ops/rc-local/atlanta/rc.local` @ `8d8fdccf21` | full md5 `f7fe55f8d489986412233664af6cf3f7`; root 755; same bytes as New York; missed on 2026-09-11, see the update note |
| `/usr/local/bin/ktp-apply-chrt.sh` | `d4ffb423` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in |
| `/home/dodserver/ktp-scheduled-restart.sh` | `4c5297d2` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `582ead5608` | SUPERSEDED |

<details><summary>3 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/usr/local/bin/ktp-report-core` `30f78040` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `762610601f` SUPERSEDED by the relay-budget change to report_core.py until the next install and host read

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## Dallas

GENERATED 1, TEMPLATED 1, MATCH 4, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `f7fe55f8` | MATCH | `KTPInfrastructure:ops/rc-local/dallas/rc.local` @ `8d8fdccf21` | full md5 `f7fe55f8d489986412233664af6cf3f7`; root 755; same bytes as New York; missed on 2026-09-11, see the update note |
| `/usr/local/bin/ktp-apply-chrt.sh` | `d4ffb423` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in |
| `/home/dodserver/ktp-scheduled-restart.sh` | `4c5297d2` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `582ead5608` | SUPERSEDED |

<details><summary>3 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/usr/local/bin/ktp-report-core` `30f78040` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `762610601f` SUPERSEDED by the relay-budget change to report_core.py until the next install and host read

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## Denver

GENERATED 1, TEMPLATED 1, MATCH 4, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `5384a5b8` | MATCH | `KTPInfrastructure:ops/rc-local/denver/rc.local` @ `8d8fdccf21` | full md5 `5384a5b81c13cc79feb957b3a7a70069`; root 755; differs from Atlanta/Dallas/New York only in the NIC name (`enp2s0f0`) |
| `/usr/local/bin/ktp-apply-chrt.sh` | `d4ffb423` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in |
| `/home/dodserver/ktp-scheduled-restart.sh` | `4c5297d2` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `582ead5608` | SUPERSEDED |

<details><summary>3 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/usr/local/bin/ktp-report-core` `30f78040` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `762610601f` SUPERSEDED by the relay-budget change to report_core.py until the next install and host read

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## New York

GENERATED 1, TEMPLATED 1, MATCH 4, THIRD-PARTY 10.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `f7fe55f8` | MATCH | `KTPInfrastructure:ops/rc-local/newyork/rc.local` @ `8d8fdccf21` | full md5 `f7fe55f8d489986412233664af6cf3f7`; root 755; same bytes as Atlanta and Dallas |
| `/usr/local/bin/ktp-apply-chrt.sh` | `d4ffb423` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in |
| `/home/dodserver/ktp-scheduled-restart.sh` | `4c5297d2` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `582ead5608` | SUPERSEDED |

<details><summary>3 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/usr/local/bin/ktp-report-core` `30f78040` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `762610601f` SUPERSEDED by the relay-budget change to report_core.py until the next install and host read

</details>

LinuxGSM: 10 files (the per-instance launchers and `lgsm/modules/command_monitor.sh`, one md5 each across instances).

## Chicago

GENERATED 1, TEMPLATED 1, MATCH 4, THIRD-PARTY 8.

| path | md5 | verdict | source | note |
|---|---|---|---|---|
| `/etc/rc.local` | `73286230` | MATCH | `KTPInfrastructure:ops/rc-local/chicago/rc.local` @ `8d8fdccf21` | full md5 `73286230706f9107f6ce1017005532c5`; root 755; the older `provision-gameserver.sh` layout plus appended `eth0` lines; no IRQ affinity block |
| `/usr/local/bin/ktp-apply-chrt.sh` | `2352211a` | GENERATED | `KTPInfrastructure:scripts/deploy-chrt-service.sh` | written by an unquoted heredoc in deploy-chrt-service.sh with the host's CPU map expanded in |
| `/home/dodserver/ktp-scheduled-restart.sh` | `4c5297d2` | TEMPLATED | `KTPInfrastructure:scripts/ktp-scheduled-restart.sh.example` @ `582ead5608` | SUPERSEDED |

<details><summary>3 files match the tip of their source</summary>

- `/home/dodserver/ktp-fleet-health.sh` `4c578405` = `KTPInfrastructure:monitoring/fleet-health/ktp-fleet-health.sh` @ `762610601f`
- `/home/dodserver/ktp-log-rotation.sh` `ebf50b31` = `KTPInfrastructure:scripts/ktp-log-rotation.sh` @ `95849ab107`
- `/usr/local/bin/ktp-report-core` `30f78040` = `KTPInfrastructure:monitoring/crashreporter/report_core.py` @ `762610601f` SUPERSEDED by the relay-budget change to report_core.py until the next install and host read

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
