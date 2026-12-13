# Runbook: data-server config traps

**What:** ways a routine change on the data server produces a result that looks
right and is not. Each one has cost real time; each has a cheap check. No count
here on purpose: this opened with "four" while the file carried more, which is
the same silent-staleness shape the runbook is about.

**When:** before editing nginx vhosts, adding a line to a `cron.d` file,
changing observability retention, or reporting a disk number.

---

## Backups belong outside the glob

nginx includes `sites-enabled/*` — the whole directory, not `*.conf`. A backup
left beside the file it backs up is therefore **loaded**, and the duplicate
`server_name` it introduces is resolved by filename order, not by intent.

`nginx -t` calls the clash a warning and exits 0, so the config passes its own
test while serving whichever block sorted first. Verify what actually loaded:

```bash
nginx -T | grep '^# configuration file'      # what nginx really read
nginx -T | grep -i 'conflicting server name' # clashes it resolved silently
```

Keep backups anywhere except the directory the service globs. The same shape
applies wherever a service reads a directory rather than a named file — `sa2`
find-globs `/etc/sysstat/`, and `cron.d` entries are read the same way.

## Backups in a docroot are not globbed — they are SERVED

The trap above is about a directory a service *reads*. A web root is worse: nginx
does not glob it, it serves whatever is requested by name. So `index.html.bak-<date>`
beside a live page is fetchable by anyone who guesses the filename, and the usual
deploy habit — copy the file, then edit it — creates exactly that.

Nothing warns you. The backup is not in any config, `nginx -t` has no opinion, and
the live page keeps returning 200.

```bash
# what is actually reachable
find /var/www -maxdepth 2 -name '*.bak*' ! -name '*fallback*'
curl -s -o /dev/null -w '%{http_code}\n' https://<host>/index.html.bak-<date>
```

Two fixes, and the second is the one that lasts:

1. Move the files out of the docroot. Delete nothing — a superseded page is still
   a record; it just does not belong on a public path.
2. Refuse the extensions at the server, so the next deploy cannot reintroduce it:

```nginx
location ~* \.(bak|bak-.*|orig|old|save|swp|swo|tmp)$ { return 404; }
```

Two cautions from applying it:

- **Do not copy a variant that also denies `.md`** unless that vhost really has no
  markdown to serve. One of ours serves `README.md` as `text/plain`, and the
  stricter rule would have 404'd it.
- **Verify with a file that exists.** After moving the backups out, a 404 proves
  the file is gone, not that the rule fired. Plant one file and one `.bak` copy of
  it, expect 200 and 404, then remove both.

A regex `location` outranks prefix locations, so check it cannot shadow an ACME
challenge block — give that block `^~` if it is a prefix match.

## An env line APPENDED to a `cron.d` file never reaches the job

cron builds each job's environment from the assignments it has read **so far**,
in file order. So a variable added at the end of `/etc/cron.d/<name>` sits below
the job line and is never exported into it. The string is in the file, a
`grep -c` for it returns 1, and the job runs on its script's default.

This is the ordinary way a one-line retention or switch install becomes a silent
no-op: the obvious edit — append — is the wrong one. Put assignments **above**
the schedule line, which is where every file under `scripts/cron.d/` already has
them.

Verify by reconstructing the environment the job actually gets, not by grepping
the file:

```bash
awk '/^[0-9*]/{exit} /^[A-Za-z_][A-Za-z0-9_]*=/{print}' /etc/cron.d/<name>
```

That output **is** the job's environment. The failure to look for is the gap
between the two reads: `grep -c VAR` returns 1 while the `awk` output does not
list `VAR`. Carry a variable already known to be live as the positive control —
if it is missing from the `awk` output too, the probe is wrong, not the install.

⚠️ **Some of these installs have no verify-by-effect at all, so this structural
check is the only evidence.** `WEAPON_RETENTION_DAYS` is the worked example: at
both the 365-day default and the ruled 36500 the nightly sweep deletes 0 rows
until the oldest row ages out, so the log line is byte-identical either way.

✅ **One half of that worked example is now a refusal rather than a warning.**
`0` used to mean opposite things to the two families of sweep in
`scripts/ktp-ac-retention.sh`: `UPLOAD_RETENTION_DAYS` and
`NET_IDENTITY_RETENTION_DAYS` are each tested at their own sweep, so `0` is a
documented hold — while `WEAPON_RETENTION_DAYS` and `TOKEN_RETENTION_DAYS` went
straight into `INTERVAL ${n} DAY`, where `NOW() - INTERVAL 0 DAY` is `NOW()` and
a zero deletes **every row up to now**, successfully and with an ordinary-looking
count in the log. A negative was worse: `INTERVAL -5 DAY` reaches five days into
the future and takes rows that have not aged at all. 🔑 **The hazard was the
ADJACENCY, not any ruled value** — the ruled `36500` sits directly beneath a
comment block saying `0` is inert, which is true of uploads and false of weapons,
**and a comment cannot refuse.** The script now requires those two to be positive
before any sweep runs, and still accepts `0` on the other two, which is their
hold. ⛔ **Do not "simplify" that asymmetry away:** `UPLOAD_RETENTION_DAYS`
defaults to `0`, so tightening it would turn every host's correct configuration
into a nightly failure. `tests/unit/test_ac_retention_positive_horizons.py` holds
both directions and carries the mutation that tightens it.

⚠️ **And `ops/cron-inventory/data/cron.d/` is a snapshot of the box, not the
box.** After any hand install there, that copy is stale and a later reader
diffing against it reads the install as absent. Refresh it in the same change.

## Observability config that changes format, not just volume

`sysstat`'s `HISTORY` is a ceiling, not a preference. Above 28 the collector
switches to `LONG_NAME=y` and starts writing `saYYYYMMDD` instead of `saDD` —
which forks the **current day's** file mid-day, leaving the morning in one file
and the afternoon in another. Raising retention past 28 is a format change;
treat it as one.

`journalctl --disk-usage` reports the default namespace only. A service logging
into its own namespace is invisible to it, so the number can sit comfortably
under `SystemMaxUse` while the directory is much larger. Measure the directory:

```bash
du -sh /var/log/journal          # the real figure
journalctl --disk-usage          # default namespace only
```

## A size cap is a retention promise that ages out from under you

`/etc/systemd/journald.conf.d/10-ktp-size-cap.conf` (tracked copy:
`ops/data-server/journald.conf.d/10-ktp-size-cap.conf`) sets `SystemMaxUse` and
`SystemKeepFree=2G`. It was `1G` on a comment budgeting "roughly 4 days at the
measured ~230MB/day"; measured, the journal spanned about a day and a half at
roughly 750MB/day, mostly the hlstatsx daemon's "Flushing player updates" lines.
The cap is now `8G`, sized for about ten days at that rate. **A cap in bytes buys
a retention window in days only at a rate nobody re-measures**, and nothing
anywhere reports that the window has shrunk, so the comment in the file is a
procedure rather than a number.

Until the 8G file is installed on the host, `/var/log/syslog*` (`ForwardToSyslog=yes`) was the
longer-lived copy of everything the journal carried. That inverts at 8G, but
syslog is still rotated by size, so the journal is the one to read first only
after you have checked its oldest entry.

Two consequences worth separating:

- `journalctl --list-boots` showed a single boot whose first entry was two days
  old against an uptime of thirteen days. That is rotation, not a reboot —
  read it as "the journal no longer reaches the start of this boot".
- `systemctl status` says `Notice: journal has been rotated since unit was
  started` and then prints nothing. The unit state survives; its output does not.

Derive the window rather than trusting the comment:

```bash
journalctl -o short-iso | head -1      # oldest surviving entry
uptime -s                              # compare: earlier means rotation
```

**For a unit whose stdout IS its report, this is data loss, not a missing trace.**
`ktp-identity-reconcile` prints its findings and exits 1 to raise them; the
weekly cadence guarantees a read long after two days. `ktp-systemd-alert` now
appends every capture to `/var/log/ktp-systemd-alert.log`
(`scripts/ktp-systemd-alert.logrotate`), which is where a failed unit's output
should be read from first.

rsyslog is a second copy — `ForwardToSyslog=yes` is in effect, so `/var/log/syslog*`
carried findings the journal had already dropped — but not a durable one: its
logrotate stanza is `rotate 4` with `maxsize 1G`, and on this box the size trigger
fires every couple of days, so that window is around a week and varies with load.
Useful for a recovery, never something to design around.

## A security update restarts services, and nothing schedules it

Ubuntu 24.04's `needrestart` APT hook (`/etc/apt/apt.conf.d/99needrestart`, run as
`-m u`) restarts every daemon still mapping a replaced library, automatically and
without a prompt, including when `unattended-upgrades` is the caller. On 2026-11-04
at 06:40 a `bind9-libs` + `libpcre2-8-0` upgrade bounced `ktp-ac-api`, `nginx` and
all 24 `hltv@` proxies within eight seconds. That drops every AC login and every
HLTV recording, at whatever hour the timer fires.

**A grep for the unit name in timers and cron cannot find this.** needrestart picks
services by library linkage, never by name, so "nothing schedules a restart of X"
can be true of every scheduler and still wrong.

It also means a binary staged over a live path goes live at the next library
upgrade, not when someone ships it. Install-then-wait is not a deploy pattern here.

`/etc/needrestart/conf.d/50-ktp-no-auto-restart.conf` (tracked copy:
`ops/data-server/needrestart/conf.d/50-ktp-no-auto-restart.conf`) adds
`override_rc => 0` entries for `ktp-ac-api.service`, `nginx.service`,
`hltv@*.service`, `hlstatsx.service` and `ktp-admin-bot.service`. The upgrade
still installs; those services are listed as
deferred and keep running the old library until restarted by hand, outside
match time. See what is pending without changing anything:

```bash
needrestart -r l -m a -l      # list mode never restarts; deferred units are listed by name
```

The entries add to the stock hash rather than replace it, so dbus, getty and
`systemd-logind` stay protected. Every other service still restarts automatically.

The last two were added after a `perl` upgrade at 06:07 ET on 2026-11-11 restarted
both. The HLStatsX daemon is a single Perl process that ingests logs for the whole
fleet, so any perl or libmysqlclient upgrade bounces it, and log lines sent during the
restart are lost. `hlstatsx-ingest-monitor.service` is deliberately not pinned.

On 2026-12-11 the operator ruled that security packages keep installing unattended
but no KTP unit restarts on its own. Two gaps were left:

- **A package restarts its own daemon.** needrestart's override only covers
  needrestart. The mysql-server upgrade at 06:09 ET on 2026-12-08 restarted MySQL
  through its own maintainer script (`invoke-rc.d mysql restart`).
  `/usr/sbin/policy-rc.d` (tracked copy: `ops/data-server/policy-rc.d/policy-rc.d`)
  reads the same drop-in and answers 101 to start, stop, restart and upgrade for
  those units. `invoke-rc.d` then exits 0, so the upgrade completes and the old
  daemon keeps running. `status`, `reload` and `rotate` are still allowed.
  For MySQL that means the preinst stop is skipped, the postinst's temporary
  server sees `ibdata1` locked and skips its root-auth step with a warning, and
  the restart is skipped. To let apt restart them during a supervised upgrade:
  `KTP_ALLOW_SERVICE_RESTART=1 apt-get upgrade`.

  ⛔ **Keep `stop` deferred together with `restart`.** Read on the box on
  2026-12-13 (`mysql-server-8.0` 8.0.46-0ubuntu0.24.04.6): the preinst runs
  `invoke-rc.d mysql stop` (`stop_server`, line 110), the postinst runs
  `invoke stop` again (line 150), and the only thing that brings MySQL back is the
  postinst's last `invoke-rc.d mysql restart` (line 414). A policy that allows
  `stop` and defers `restart` therefore leaves MySQL **down** after every upgrade
  until someone starts it by hand. nginx is safe either way: its `prerm` stops
  only on `remove`, and its postinst runs `upgrade || restart` only while nginx is
  running.

  What the deferred stop leaves unverified: neither maintainer script migrates
  data, and the preinst's remaining work (user and group, `chown` of the datadir,
  a free-space check) is safe with the server up. The postinst's `test_mysqld_startup`
  runs the new `mysqld --verbose --help --innodb-read-only` against the live
  datadir, and nothing on record shows how that behaves while the old server holds
  it, because no MySQL upgrade has landed since `policy-rc.d` was installed. If it
  fails, the postinst exits non-zero: `mysql-server-8.0` stays half-configured,
  the old daemon keeps serving, and unattended-upgrades reports the error. Recover
  in a maintenance window with
  `KTP_ALLOW_SERVICE_RESTART=1 dpkg --configure -a`, which lets the scripts stop,
  check and restart MySQL as they would without the policy.
  Since 2026-12-13 unattended-upgrades no longer installs MySQL at all (see
  "MySQL is upgraded by hand" below), so only a hand `apt-get` run without
  `KTP_ALLOW_SERVICE_RESTART=1` can reach this path.
- **Units missing from the list.** `lan-web`, `hud-observer`, `hud-observer-web`,
  `ktp-profile-aggregator` and the `actions.runner.*` CI runners were restarted by a
  libc upgrade at 06:22 ET on 2026-12-09. They are now in the drop-in.

`ktp-pending-restarts.timer` (08:00 ET) runs `needrestart -b` and posts to the
ops-daily channel when deferred units, a newer kernel or microcode, or
`/run/reboot-required` are waiting: on each change, weekly while unchanged, and
once when it clears. A HUD restart re-mints pseudonym tokens, so pick its time too.
It also posts when a MySQL upgrade is held (next section).

## MySQL is upgraded by hand

On 2026-12-13 the operator ruled that MySQL leaves unattended upgrades and is
upgraded by hand in a quiet window. A MySQL upgrade stops the server, and the
deferral above only works if `stop` and `restart` are deferred together, which
leaves the new package installed over a running old server until someone restarts it.

`/etc/apt/apt.conf.d/52ktp-unattended-mysql-blacklist` (tracked copy:
`ops/data-server/apt/apt.conf.d/52ktp-unattended-mysql-blacklist`) adds `mysql-`
and `libmysqlclient` to `Unattended-Upgrade::Package-Blacklist`. unattended-upgrades
matches each entry with `re.match`, from the start of the name, so this holds
`mysql-server`, `mysql-server-8.0`, `mysql-server-core-8.0`, `mysql-client-8.0`,
`mysql-client-core-8.0`, `mysql-common` and `libmysqlclient21`, and not
`libdbd-mysql-perl`. A package that needs a newer held package is held with it.
On this box they all come from Ubuntu's own `noble-updates` / `noble-security`
(`mysql-common` from `noble`). `/usr/sbin/policy-rc.d` is unchanged.

`ktp-pending-restarts` (08:00 ET) compares each held package's installed version
with its apt candidate and posts "upgrade held for a hand install" to ops-daily,
naming the versions and whether the candidate is in a `-security` pocket. It posts
again weekly while the upgrade waits and once after it is installed. `apt-daily`
refreshes the lists, so a new release shows up the morning after it is published.

Check the hold without changing anything:

```bash
apt-config dump Unattended-Upgrade::Package-Blacklist     # lists "mysql-" and "libmysqlclient"
unattended-upgrade --dry-run -d 2>&1 | grep -i -E 'blacklist|mysql'
```

The dry run logs `Initial blacklist: mysql- libmysqlclient`. When a MySQL update is
out, MySQL packages must not appear on its `Packages that will be upgraded:` line.

### The hand upgrade

1. **Pick the window.** No match live on any server, and clear of the 03:00 ET
   restarts and the nightly backup. While MySQL is down, HLStatsX ingest, AC logins,
   the profile aggregator and lan-web all fail.
2. **Look first.**
   ```bash
   apt-get update
   apt list --upgradable 2>/dev/null | grep -i -E 'mysql|libmysqlclient'
   apt-get -s install --only-upgrade mysql-server mysql-server-8.0 mysql-server-core-8.0 \
       mysql-client-8.0 mysql-client-core-8.0 mysql-common libmysqlclient21
   df -h /var/lib/mysql /root
   ```
   The simulation must move only MySQL packages.
3. **Take a fresh dump outside the live directories**, with the flags
   `ktp-backup.sh` uses:
   ```bash
   set -o pipefail
   install -d -m 700 /root/mysql-upgrade-backups
   ts=$(date +%Y%m%d-%H%M%S)
   for db in hlstatsx hlstatsx_lan ktp_lan; do
     mysqldump --defaults-extra-file=/root/.ktp-backup.my.cnf --no-tablespaces \
         --single-transaction --quick "$db" | gzip > "/root/mysql-upgrade-backups/${db}_$ts.sql.gz" \
       || echo "DUMP FAILED: $db"
   done
   for f in /root/mysql-upgrade-backups/*_$ts.sql.gz; do echo "$f: $(zcat "$f" | tail -1)"; done
   tar czf "/root/mysql-upgrade-backups/etc-mysql_$ts.tgz" /etc/mysql
   cp -a /var/cache/apt/archives/*mysql*_"$(dpkg-query -W -f '${Version}' mysql-server-8.0)"_*.deb \
       /root/mysql-upgrade-backups/ 2>/dev/null || echo "no cached debs for the running version"
   ```
   Every dump must end `-- Dump completed`. These cover the three application
   databases, not MySQL's own users and grants. The old `.deb` files are only in
   apt's cache if an earlier upgrade left them there; Launchpad keeps every
   published build.
4. **Upgrade.** `KTP_ALLOW_SERVICE_RESTART=1` lets policy-rc.d allow the maintainer
   scripts' stop and restart. Only the packages being installed run scripts, so no
   other deferred unit restarts.
   ```bash
   KTP_ALLOW_SERVICE_RESTART=1 apt-get install --only-upgrade mysql-server mysql-server-8.0 \
       mysql-server-core-8.0 mysql-client-8.0 mysql-client-core-8.0 mysql-common libmysqlclient21
   ```
5. **Verify.**
   ```bash
   systemctl is-active mysql
   mysqld --version
   dpkg -l | grep -E 'mysql|libmysqlclient'          # every line ii, none iF or iU
   mysql --defaults-extra-file=/root/.ktp-backup.my.cnf -e \
       'SET SESSION max_execution_time=10000; SELECT VERSION(); SELECT COUNT(*) FROM hlstatsx.hlstats_Servers;'
   journalctl -u mysql --since '-15 min' | grep -i -E 'error|upgrad'
   ac=$(systemctl show ktp-ac-api -p Environment --value | grep -o 'ASPNETCORE_URLS=[^ ]*' | cut -d= -f2)
   curl -fsS "${ac/0.0.0.0/127.0.0.1}/health"; echo
   journalctl -u ktp-ac-api --since '-15 min' | grep -i -c -E 'mysql.*(error|exception)'
   needrestart -r l
   ```
   The AC API's `/health` answers without touching the database, so it proves the
   process is up and nothing more; the journal grep is the database leg and should
   count 0. `needrestart` lists the units still mapping the old `libmysqlclient`
   (`hlstatsx` reads MySQL through it); restart those by hand outside match time.
   Check that HLStatsX is ingesting again (`hlstatsx-ingest-monitor`).
6. **Rollback.** Do not delete or move `/var/lib/mysql`.
   - Half-configured package (`iF`): read `/var/log/mysql/error.log`, then
     `KTP_ALLOW_SERVICE_RESTART=1 dpkg --configure -a`.
   - Server will not start on the new build: read the error log first. Installing
     the old `.deb` over a datadir the new server has already opened is not a
     reliable rollback in MySQL 8.0; check the release notes before trying. The
     sure path is the dumps in `/root/mysql-upgrade-backups/`, loaded into a working
     server.

## Measuring disk through a symlink

`/var/www/fastdl/demos` is a symlink. `du -sh` does not follow it and reports
effectively nothing, which reads as "the demo archive is empty" rather than
"this tool declined to look". `find` does not follow it either, so file counts
taken there are wrong the same way.

```bash
du -shL /var/www/fastdl/demos    # -L follows the link
```

Prefer the real path when you have it. Any disk figure taken without one of
these is worth re-deriving before it goes in a report.

## A map's texture WADs are NOT under `maps/`, and one 404 there is correct

The engine prepends `dod/` to every download request and asks for a map's texture wads at
`/dod/<name>.wad` — **one level above `maps/`**. So `fastdl.ktpdod.com/dod/maps/` carries `.bsp`,
`.res` and `.txt` and **zero** `.wad`, which reads to a human browsing for one as "they aren't
hosted" while the client is fetching them without trouble.

⛔ **Do not copy wads into `/var/www/fastdl/dod/maps/`.** No client ever requests that path, so a
copy there is dead weight that also has to be kept in sync. The fix is to list them where they
are; `scripts/ktp-fastdl-indexes.py` renders the `/dod/` page's wads as their own linked section
and points `maps/` at it.

⛔ **`halflife.wad` 404s and that is correct.** 28 of the 78 maps on FastDL name it in their
worldspawn `wad` key, and it ships with the base game — every client already owns it. A sweep that
treats every unresolved wad reference as a gap reports it as the biggest one.

⚠️ **A BSP wad reference is not proof a texture is missing.** Textures can be embedded in the BSP's
own texture lump, so a map can name a wad nobody hosts and still render correctly. Measured
2026-09-15: 78 `.bsp`, 14 with no `wad` key at all, 80 distinct wads referenced, 70 on disk; **39
distinct wads unresolved, of which `halflife.wad` is one.** The other 38 span eight maps
(`dod_harrington`, `dod_saints_b1`, `dod_heutau`, `dod_dog1`, `dod_schwetz`, `dod_thunder`,
`dod_ramelle`, `para_glider`) and are absent from `/home/dod/distribute/` too, so they are not a
publish gap. Only `dod_harrington` is in the live mapcycle. Controls on that probe: `dod_anzio.wad`
present in both trees, `zzzNOPE.wad` in neither.

⚠️ **`.res` files are a weaker surface than the BSP.** Only 46 of the 78 maps have one and only 31
name a wad, so a `.res`-only sweep sees 35 distinct wads where the BSP `wad` key sees 80. Read the
BSP entity lump; `scripts/precache_audit.py` already does.
