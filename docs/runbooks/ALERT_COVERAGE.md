# Runbook: what is alerted, and what is not

**Measured 2026-09-10** against the repo and against the live data server
(`neindataatl`), read-only. Rows marked **unverified** could not be checked from
a workstation and need a fleet-side look — see [Unverified](#unverified).

This file answers *what is watched*. [`ALERT_ROUTING.md`](ALERT_ROUTING.md) answers
*where it lands and how loud*, and carries the producer → lane table, the measured
per-producer volumes and the severity canon.

## Why this exists

Nine independent checks alert into Discord, each with its own state file, its
own fail-streak rule and its own cooldown. Every one of them was written well
and for a specific incident. What no document said, until this one, is which
failure modes are covered by *any* of them — so the only way to find a hole was
for something to break inside it and stay quiet.

That has happened five times, and each time the check that now exists was built
after the outage rather than before it:

| Date | What went unnoticed | For how long |
|---|---|---|
| 2026-08-10 | `hltv@27035` died inside `Proxy::Init`; the wrapper stayed alive so systemd read `active (running)` | 9h48m — the 12man played on NY 1 that evening was never recorded |
| 2026-08-16 | A scheduled backup run simply did not happen; cron firing nothing produces no output | 5 days, found by measuring the archive by hand |
| 2026-08-25 | `hltv-demo-renamer` wedged on a half-open SSH session and sat `active` | 53h; every match demo in the window went unrenamed and was purged |
| 2026-07-22 | LinuxGSM `command_monitor.sh` stopped parsing on the LAN box; monitor exited 2 every minute, silently | 9 days, including a 3h outage monitor sat through |
| 2026-08-12 | `ktp-render-banlist` ran every minute and failed every minute, keeping its exit timestamp fresh | Until the three-legged check was added |
| 2026-09-08→22 | Six AC evidence bundle uploads aborted before the API saw them ("lost" as seen at the abort: the client's retry queue, `PendingUploadStore`, already re-offered a dropped upload at next login, and whether these six arrived later was not checked); nginx logs the cause at `info`, below the default `error` level, so `api.ktpdod.com.error.log` has been 0 bytes since 2026-07-18 | The whole fortnight — found by reading the access log, not by an alert |
| 2026-10-07 | A match-half had 100% of eleven event types rejected. `capture-loss` was watching, running hourly, and silent: it averages a flat 24 hours, so the dead half landed under its 5% warn | Found by an evidence pass over the rows, not by the alert built for exactly this |
| 2026-10-12 | `ktp-weekly-outliers.service` exited `203/EXEC` — systemd could not execute the wrapper its `ExecStart` names, because the wrapper was never installed. `OnFailure` fired, into the channel this board rules EXPECTED; and the health sweep's ignore entry for that unit matched on the unit NAME, so it accepted an exec failure exactly as it accepts the by-design exit 1 | A week's report. Both alarms worked and both were muffled by design; found by hand |

The pattern is the same every time: **a component that is dead in a way its
watcher cannot see**. The 10-07 entry is the variant worth knowing, because the
watcher existed and ran: **a check can be live, correct and still unable to see
the fault, because of the shape of its aggregation**. The 10-12 entry is the
variant after that: **a watcher deliberately silenced for one accepted failure
accepts every other failure of the same unit**, because the thing it was keyed
on was the name and not the status. The shapes that do this are below the matrix
legend. This table is the inventory that makes the next one findable before it
costs a match.

## How to read the matrix

- **Detected** — something observes the failure mode at all.
- **Alerted** — a human is told, without anyone going looking.
- **Remediated** — recovery happens without a human.

A row that is detected but not alerted is a report nobody reads. A row that is
alerted but not remediated is fine, and is most of this estate.

## Shapes that make a `yes` in this matrix untrue

Every one has already happened here, and none leaves a gap a reader of the matrix
can see — the row says *alerted*, the check runs on schedule, and the fault goes
past it anyway. Test a new row against every shape below before writing `yes`.

- **A cumulative counter under a windowed headline makes the worst night and an
  ordinary one produce the same number.** The headline is an average, and an
  average is the one statistic a localised fault cannot move. `capture-loss`
  summed a trailing 24 hours per event type and warned at 5%, so the match-half
  on 2026-10-07 that lost 100% of eleven event types divided by a day of healthy
  traffic and landed under the threshold. `disk-growth` hit the same shape from
  the other side — a magnitude bucketed into the alert key, so the set
  comparison read a rising rate as a recovery. **Keep the aggregate and add a
  leg at the granularity the fault actually has** (per half, per unit, per run),
  reduced to the worst one rather than the mean. Keep that leg's alert key
  constant and put the identity in the body, or the key ages out of the trailing
  window and announces a recovery for something that never recovered.
- **An alert threshold above everything ever observed is an alert that cannot
  fire.** It passes review, runs forever, and reports a clean estate. Set every
  threshold from the measured distribution of the thing it watches; when that
  distribution has not been measured, say so at the constant and name the one
  query that would settle it. A number borrowed from a sibling check is not
  evidence — a per-half rate and a 24-hour average are different distributions,
  and the same figure can be far too tight on one and unreachable on the other.
  A threshold worth keeping also has a test that goes red when somebody pushes
  it out of reach.
- **An ignore keyed on a NAME accepts every way that thing can fail.** A unit
  silenced because one of its exits is a finding rather than a fault is then
  silenced when it cannot start at all. `ktp-weekly-outliers.service` exits 1
  when the Monday report finds an outlier; on 2026-10-12 it exited `203/EXEC`
  because its `ExecStart` wrapper was not installed, and the name glob swallowed
  that too. **Key an accepted failure on the STATUS** — `FAILED_UNIT_IGNORE_EXIT`
  takes `glob=status` pairs for exactly this. ⚠️ `ExecMainStatus` alone is not
  enough: a unit killed by a signal reports the SIGNAL NUMBER there, so `=1`
  would accept a `SIGHUP` death as the accepted exit. `ExecMainCode` is the
  `CLD_*` reason (1 is `CLD_EXITED`) and both must agree. And a status that
  cannot be read must REPORT — an unreadable property inheriting an ignore is
  the same hole one level down.
- **A counter can record THAT something was rejected and not WHY, and the gap is
  invisible because the counter is non-zero.** `ktp_capture_health` has one
  reason column, `correlation_failure_count`, and on the 2026-10-06 lost half it
  accounted for **1,869 of 11,700 rejections — 16%**. The other 84% are rejected
  with every reason column at zero, there is no second reason column and no
  rejection-reason table in `hlstatsx`, so the row proves a loss happened and
  cannot say what caused it. **A rejection counter needs a reason beside it, or
  the alert it feeds can only ever page a human to go and read logs.**
- 🔴 **AND ONE THAT RUNS THE OTHER WAY, MANUFACTURING A DEAD CHECK OUT OF A
  HEALTHY ONE: the health LOG cannot answer *"has this check ever fired"*, so
  grepping it for a check's name is not a measurement of coverage.**
  `ktp-data-server-health.sh` alerts on transitions only, and an item's key
  reaches `/var/log/ktp-data-server-health.log` only on the `TRANSITIONS:` line
  — a persistently-down item is counted in `no transitions (currently down: N)`
  and never named again. Measured 2026-10-30: `no transitions` on 635 lines of
  the live log and 382 of `.1`, against a handful of `TRANSITIONS:` lines.
  ⛔ **So a token's count in that log measures how often a check's state
  CHANGED, never whether its gate can open.** ➡️ **The instrument is
  `/var/lib/ktp-data-server-health.json` — `.down[]` with `since` and
  `fault_since` — not the log.** ⚠️ **And the keys are UNIT NAMES, not prose: a
  grep for `voice taunt` or `map coefficient` cannot match
  `ktp-voice-taunts.timer=…` or `failed-unit:ktp-map-coefficients.service`.**
  Measured in the same pass: `map coefficient` returns 0 while
  `map-coefficients` returns 2, and both are real `failed-unit:` transitions on
  2026-10-15 — down at 00:17, recovered at 09:17 — so the prose spelling turned
  a check that had provably fired into one that had *"never printed a line"*.
  `voice-taunts` and `hltv-api` are genuinely 0 in both spellings (positive
  control `weapon-context` 672, nonsense token 0) and that is the benign
  reading, settled by their gates rather than by their silence:
  `hltv-api.service` reads `active`, the drift log's staleness leg measured
  42,394 s against its 172,800 s threshold, and `ktp-voice-taunts.service`
  finishes clean nightly in the journal. 🔑 **The sibling firing is what makes
  finding-only a measurement here instead of an inference** — the two silent
  gates are the same shape as the one that opened.

---

## Game fleet — 24 instances across 5 hosts

| Failure mode | Detected | Alerted | Remediated | By what |
|---|---|---|---|---|
| Game server process dies | yes | no | **yes** | LinuxGSM monitor cron, per host, per instance (`docs/LINUXGSM.md`) |
| Game server unreachable by A2S | yes | no | no | `support-poller`, 60s, `DOWN_AFTER = 3` consecutive runs (the streak carries between runs in `detail.json`) — a status page, not an alert path |
| Poller itself dies | yes | no | no | `status.py` `STALE_AFTER = 240` renders UNKNOWN rather than a green fleet |
| LinuxGSM monitor patch reverted by `update-lgsm` | **yes, new** | no | no | `ktp-monitor-patch-check.sh`, weekly via the fleet audit — nothing before PR #297 |
| Patched `command_monitor.sh` fails to parse | **yes, new** | no | no | same; this is the 2026-07-22 shape |
| HLTV proxy dies while its wrapper lives | yes | yes | no | `ktp-hltv-liveness.sh` — fail-streak plus alert cooldown |
| HLTV proxy bound but never connected to its game server | **yes, new** | **yes, new** | no | `ktp-hltv-liveness.sh` alerts when a proxy's newest `auto_*` demo goes stale; `hltv-restart-all.sh` counts a proxy only once it has connected. Before this, a proxy answering `Not connected.` passed both |
| HLTV instance coverage gap (27020-27044) | yes | yes | no | `ktp-data-server-health.sh`, hourly |
| Host disk or inode exhaustion | yes | yes | no | `ktp-fleet-health.sh` disk leg (2026-09-18), per host, every minute, 75% warn / 72% clear on bytes or inodes — needs the per-host rollout to be live |
| Configuration drift between hosts | yes | yes | no | `ktp-fleet-audit.sh`, Monday 05:00 ET, posts only NEW items |
| `~/restart-all-servers.sh` / `~/status.sh` drift | yes | no | no | `ktp-restart-drift.py` — read-only, **run by hand only, on no schedule** |
| Binary md5 drift from the repo baseline | yes | yes | no | fleet audit; **15 items open as of 2026-09-07** |
| A config set on the instances and never mirrored into `/home/dod/distribute` — reverted fleet-wide by the next push of that file, silently | **yes, new** | **yes, new** | no | `audit-distribute-drift.py`, weekly via the fleet audit. Nothing watched this before: the distributor is event-driven with no startup sync, so tree and fleet were compared only by hand. This is the 2026-08-19 `discord.ini` shape, and `ktp_maps.ini` / `users.ini` before it — see [`DISTRIBUTE_DRIFT.md`](DISTRIBUTE_DRIFT.md) |
| A deploy-tree file carrying per-instance data that no `excludePatterns` declares | **yes, new** | **yes, new** | no | same check, hazard leg — reported on every run, not only on a change |
| A push that reached part of the fleet and was never retried | **yes, new** | **yes, new** | no | same check, `partial` / `absent` shapes |
| A config KEY on the instances and in no source file — **deleted** on all 24 by the next push of that file | **yes, new** | **yes, new** | no | `audit-config-key-drift.py`, weekly via the fleet audit. The file-level check above calls this `discord.ini differs` and can say no more; this one names the key and reports which side is missing it. This is the exact half of the 2026-08-19 incident that broke match embeds — `discord_channel_id_default` was deleted, and a missing key is not an error anywhere in the stack — see [`CONFIG_KEY_DRIFT.md`](CONFIG_KEY_DRIFT.md) |
| A config KEY in the source and on no instance — **imposed** on all 24 by the next push | **yes, new** | **yes, new** | no | same check, `instance-missing`. Found `mp_clan_readyrestart` set in 34 source map configs and on no instance |
| A key-drift sweep that reached fewer than 24 instances, or could not parse a config | **yes, new** | **yes, new** | no | same check — a level, not a transition. Exit 2, and the gate fires every run. A partial sweep reported as clean is how the 2026-08-19 revert stayed invisible for six weeks |

## Data server — services

`ktp-data-server-health.sh` (hourly cron) and `OnFailure=` are two independent
paths, and a unit needs only one of them. `OnFailure=` fires the moment a unit
fails; the health check catches a unit that is down for any reason including one
that never "failed", and alerts on state transitions only.

| Unit | `OnFailure=` | In `CRITICAL_SERVICES` | Covered |
|---|---|---|---|
| `mysql.service` | yes | yes | yes |
| `nginx.service` | yes | yes | yes |
| `hlstatsx.service` | yes | yes | yes |
| `hltv-api.service` | yes | yes | yes |
| `ktp-ac-api.service` | yes | yes | yes |
| `ktp-file-distributor.service` | yes | yes | yes |
| `hltv-demo-renamer.service` | yes | yes | yes, plus two liveness legs |
| `ktp-profile-aggregator.service` | **no** | yes | yes — by the health check alone, plus a work-done leg: `ktp-profile-aggregator=stale` when no `ktp_telemetry_watermarks` row has moved in 15 minutes (`AGGREGATOR_STALE_SEC`), which catches a daemon hung on a MySQL lock or crash-looping while `is-active` passes; and per endpoint, `ktp-profile-aggregator-endpoint=<ip:port>` when one endpoint's base watermark has not moved in an hour (`AGGREGATOR_ENDPOINT_STALE_SEC`) while another is current, which catches a rebuilt host refused by the pinned `known_hosts`, a server starved in catch-up, or a server that is down (retired endpoints go in `AGGREGATOR_EXCLUDED_ENDPOINTS`) |
| `hud-observer.service` | yes | no | yes |
| `hud-observer-web.service` | yes | no | yes |
| `hltv-restart.service` | yes | no | yes |
| `ktp-identity-reconcile.service` | yes | no | yes |
| `ktp-hlstatsx-ingest-monitor.service` | yes | no | yes |
| `ktp-weekly-outliers.service` | yes | no | by design: exit 1 means a player-half scored at or above `--alert-z` this week, so the Monday alert IS the report's delivery (the embed carries the top rows from stdout); the report is at `/var/lib/ktp-weekly-outliers/latest.md`. The unit then sits `failed` until next Monday, which is the finding, not a fault — it is in the health sweep's `FAILED_UNIT_IGNORE_EXIT` at `=1` for that reason (added 2026-10-10 after six days of re-reports). ⛔ **Not the name-only `FAILED_UNIT_IGNORE`, which is empty and must stay empty for this unit:** a name glob accepts every way it can fail, and that is exactly how the `203/EXEC` above went unreported. So **`systemctl --failed` naming this one unit is the expected steady state for six days out of seven, and an empty `--failed` on a Monday that found outliers would be the surprise** |
| `ktp-voice-taunts.service` | yes | no | a failing run alerts; there is no alert exit, the file is the product |
| `ktp-own-weapon-kills.service` | yes | no | a failing run alerts; exit 3 = only the public snapshot upsert failed (the file is still written) |
| `ktp-lan-traffic.service` | yes, once `dropins/ktp-lan-traffic.service.d/` is installed; the live unit has none | no | a failing run alerts: exit 2 means it could not read the logs or write the file, exit 1 that the log is not in the `lanweb_insights` format. A rotation mid-read is re-listed and is not a failure |
| `ktp-reports.service` | yes, once the unit from `systemd/` is reinstalled; the live unit has none | no | a failing run alerts; `ktp-reports.timer` is not in `CRITICAL_TIMERS`, so a timer that stops firing does not. The journal only says `exit-code`; the cause is in `/var/log/ktp-report-service.log` |
| `ktp-admin-bot.service` | **no** | **no** | not critical — operator ruling 2026-09-18; a `failed` exit is still caught by `failed-unit:` |
| `ktp-frag-diag-tail.service` | **no** | **no** | not critical — operator ruling 2026-09-18; a `failed` exit is still caught by `failed-unit:` |
| any other unit systemd calls `failed` | — | via `failed-unit:<name>` | yes — `systemctl --failed` is a producer for the health check since 2026-09-16 |

Both are long-lived daemons currently `active (running)`. The operator ruled
on 2026-09-18 that neither is critical: a clean exit or a stuck-inactive state
pages nobody, by decision, not by omission. A `failed` exit is still reported
once by the `failed-unit:` producer.

## Data server — timers and scheduled work

⛔ **Do not read a count here — derive it.** This line said *"covers ten timers as of
2026-09-16"* and the list had moved twice since. Both numbers that matter are one command
each, and a disagreement between them is itself the finding:

```bash
sed -n '/CRITICAL_TIMERS=(/,/^)/p' scripts/ktp-data-server-health.sh | grep -cE '^\s+[a-z0-9-]+\.timer'
ssh <data> "sed -n '/CRITICAL_TIMERS=(/,/^)/p' /usr/local/bin/ktp-data-server-health.sh | grep -cE '^\s+[a-z0-9-]+\.timer'"
ssh <data> "systemctl list-timers --all --no-legend | awk '{print \$NF}' | grep -E '^(ktp|support|hltv)-' | sort"
```

🔑 **And the number to compare it against is the LIVE timer list, not this table** — a timer
that exists on the box and appears in neither is invisible to both mechanisms and to this
document, which is how four of them sat here unlisted until 2026-10-12.

| Timer | In `CRITICAL_TIMERS` | If it silently stops |
|---|---|---|
| `hltv-restart.timer` | yes | alerted |
| `ktp-render-banlist.timer` | yes | alerted, on three independent legs |
| `ktp-demo-publish.timer` | yes | alerted |
| `ktp-hltv-liveness.timer` | yes (2026-09-16) | **the HLTV liveness check stops and nothing notices** |
| `ktp-hlstatsx-ingest-monitor.timer` | yes (2026-09-16) | ingest monitoring stops silently |
| `ktp-weekly-outliers.timer` | yes (2026-10-05) | the weekly outlier report stops and nobody notices until someone asks why Monday was quiet |
| `ktp-voice-taunts.timer` | yes (2026-10-23) | the nightly voice-taunt report stops; `latest.md` keeps yesterday's numbers and reads as current |
| `ktp-own-weapon-kills.timer` | yes (2026-10-31) | the nightly own-weapon kill report stops; the public page keeps yesterday's snapshot and reads as current. A failing RUN alerts (`OnFailure=` via `dropins/ktp-own-weapon-kills.service.d/`); exit 3 means only the website upsert failed: the dated markdown is still written and the unit still fails, so the alert fires. ⚠️ **The report script is `/usr/local/bin/own_weapon_kills.py`, with an underscore and no `ktp-` prefix** — a probe for `ktp-own-weapon-kills*` in `/usr/local/bin` finds nothing and reads as *script absent* while it is installed. ⚠️ **Enable the timer before (or with) the health-script install that carries this entry.** A disabled or absent timer fails the `active` **and** `enabled` leg, but the health check alerts on a CHANGE of state, so that order mistake costs one alert and then a standing entry in the *currently down* list — not an hourly page. ➡️ **Settle it on the box:** `systemctl show ktp-own-weapon-kills.timer -p LoadState -p UnitFileState -p ActiveState`, and `grep -c own-weapon-kills /usr/local/bin/ktp-data-server-health.sh` for whether the deployed health script carries the entry. |
| `ktp-stats-export.timer` | yes (2026-09-16) | exports stop; last file stays in place and reads healthy |
| `ktp-corpus-push.timer` / `-denver` | yes (2026-09-16) | corpus pushes stop silently |
| `ktp-roster-history-audit.timer` | yes (2026-09-16) | audit stops silently |
| `ktp-identity-reconcile.timer` | yes (2026-09-16) | the *service* has `OnFailure=`, so a failing run alerts; a timer that stops firing does not |
| `ktp-install-freshness.timer` | yes (2026-10-13) | nothing reports that the box has drifted from the repo — and the drift this job exists to find is itself silent, so a stopped timer and a clean estate produce the same output. A failing RUN alerts (`OnFailure=` via `dropins/ktp-install-freshness.service.d/`), and `SuccessExitStatus=0` only. A failing run means the check could not look (exit 2); a drifted estate exits 0 and is carried by the transition post, so drift never fails the unit. 🔻 **SETTLED ON THE BOX 2026-11-07, AND THERE IS NO PAGE: the timer is `loaded`, `enabled` and `active`**, last run Fri 2026-11-06 06:24:52 EST, next elapse Sat 2026-11-07 06:24:59 EST, and its service `Finished` cleanly. ⛔ **The stale side was the REPO, not the box** — `scripts/systemd/ktp-install-freshness.timer` carried `⛔ NOT INSTALLED OR ENABLED — proposal` on its own first line while its `.service` twin next to it said `✅ LIVE: installed and enabled`, so the pair contradicted itself and this row was built on the wrong half. Corrected in the same change. 🔑 **`scripts/ktp-install-freshness.sh` already recorded that this exact header *“said NOT INSTALLED OR ENABLED for weeks after it was turned on”* — it rotted a second time, which is why the remedy here is the derivation below rather than another corrected sentence.** ⚠️ **The hazard the row describes is real and unchanged in shape:** the `CRITICAL_TIMERS` leg flags anything that is not `active` **and** `enabled`, so an entry for a unit nobody installed is an hourly page that can never clear by itself — the one failure mode that trains a reader to skim this report. ➡️ **So settle it on the box, never from a header here:** `systemctl cat ktp-install-freshness.timer` (`show` on a nonexistent unit answers like a stopped one), then `systemctl show ktp-install-freshness.timer -p LoadState -p UnitFileState -p ActiveState --value` and `grep -c 'ktp-install-freshness' /var/lib/ktp-data-server-health.json`. ⚠️ The entry was added *so the units could be installed* — the runbook rule below requires a timer and its entry in one change, and the entry went first, which is the rule met in the order that leaves this gap |
| `ktp-map-coefficients.timer` | yes (2026-10-14) | the weekly refit stops, in the quietest way available: it only ever PROPOSES, never writing to `main`, so the committed coefficient table stays put and keeps serving — indistinguishable from "the maps have not changed". The 2026-10-14 dry run is the measure: after weeks unfitted it proposed 13 changes, one of them a map whose alive coefficient had halved. ⚠️ **No `OnFailure=`** — no unit-level directive and no drop-in under `scripts/systemd/dropins/`, against `ktp-stats-export.service.d/` as a control that has one — so a failing run reaches only the hourly sweep's generic `failed-unit:` leg, which covers it purely because a weekly oneshot sits `failed` long enough to be sampled. `TimeoutStartSec=3h`, `Mon 14:00 UTC` |
| `ktp-hitreg-score.timer` | yes (2026-12-01) | hit-registration scoring stops; the `hitreg-reg` leg keeps reading an ageing window and `hitreg-reg=stale` takes seven days to say so. A failing RUN alerts (`OnFailure=` via `dropins/ktp-hitreg-score.service.d/`); exit 2 means the query failed or timed out. Hourly at `:07`, ahead of the `:17` health check. ⚠️ **Enable the timer before the health-script install that carries this entry**, or the entry is one alert and then a standing *currently down* item |
| `ktp-monday-reminder.timer` | **no** | reminder stops; human-visible |
| `ktp-pending-restarts.timer` | **no** | the daily "restart pending" note stops, so deferred MySQL, nginx and HLTV restarts wait unnoticed while the services keep running old code, and a MySQL upgrade held out of unattended-upgrades waits unnoticed too. A failing RUN alerts (`OnFailure=` in the unit); a timer that stops firing does not |
| `ktp-migrations-applied-check.timer` | **no** — on purpose, it ships uninstalled | the daily AC migrations-applied check stops and a stale migration ledger goes unnoticed again. Watched by its success stamp instead: `ktp-data-server-health.sh` leg `ktp-migrations-applied-check` pages on a missing or two-day-old `last-checked` once the timer file is installed. A finding or a could-not-check fails the run, which alerts through `OnFailure=` via `dropins/ktp-migrations-applied-check.service.d/`. [`MIGRATIONS_APPLIED_CHECK.md`](MIGRATIONS_APPLIED_CHECK.md) |
| `ktp-mmr-import.timer` | **no** — on purpose, it ships uninstalled | the published MMR payloads stop reaching the site; the profile card and the methodology page keep the last revision and read current. A failing RUN alerts (`OnFailure=` present); exit 2 is a fetch failure, 1 an import refusal. Log: `/var/log/ktp-mmr-import.log`. Daily `15:27 UTC` |
| `ktp-reports.timer` | **no** | report regeneration stops; the last files stay in place and read current. A failing RUN alerts (`OnFailure=` present) — the journal only says `exit-code`, and the cause is in `/var/log/ktp-report-service.log`. Fires at `:04,:19,:34,:49` |
| `ktp-telemetry-export.timer` | **no** | the baseline export stops; the last baseline stays in place and reads current, so the site's telemetry page goes stale with no error. A failing RUN alerts (`OnFailure=` present). Hourly at `:40` |
| `ktp-lan-traffic.timer` | **no** | the nightly dodworldseries.com counts stop; `/admin/insights` keeps the last days and its traffic panel simply ends there. A failing RUN alerts (`OnFailure=` via `dropins/ktp-lan-traffic.service.d/`); a timer that stops firing does not. Nightly `00:20` ET |
| `ktp-ac-flagged-payload-retention.timer` | **no** | the weekly flagged-payload sweep stops, so payloads are retained past their window — the direction that keeps evidence rather than losing it, which is why this is the least urgent of the four. ⚠️ **No `OnFailure=`** (measured 2026-10-12, against `ktp-stats-export.service` as a control that has one), so a failing run is caught only by the hourly sweep's generic `failed-unit:` leg — and only because it is weekly, so the oneshot sits `failed` long enough to be seen. `Sun 05:30` ET |
| `ktp-match-retention.timer` | **no** | the daily sweep of non-official matches stops and scrim, 12-man and test rows stay past their 14-day window, with no error. ⚠️ **No `OnFailure=` in the shipped unit**, so a failing run is caught only by the hourly `failed-unit:` sweep. The script is installed; whether the timer is enabled was not read when this row was added, so check `systemctl list-timers ktp-match-retention.timer` before adding it to `CRITICAL_TIMERS`: an entry for a timer that is not running pages every hour. Daily `05:20 UTC` |
| `ktp-wave-sweep.timer` | **no** — retired, not installed anywhere | nothing: the sweep runs from the workstation through `scripts/ktp-wave-sweep.py`, and the unit file only stays in the repo to say so |
| `support-poller.timer` | **no** | the `/servers` push stops and the site goes stale. ⚠️ **No `OnFailure=`, and at `OnUnitActiveSec=60s` an intermittent failure is re-run and cleared long before the hourly `failed-unit:` sweep looks.** Watched by work done instead: the poller writes `/var/lib/support-web/last-push` after each accepted push, and `ktp-data-server-health.sh` leg `support-poller-push` pages when it is missing or older than 15 minutes. A missing push secret now exits 8 rather than 0, so it also stops the stamp |

🔑 **THE LAST FOUR ROWS WERE ADDED 2026-10-12 AND THEIR ABSENCE WAS THE FINDING.** This
document's own rule is that adding a timer means adding a row here in the same change, and
four live timers had none — so a reader checking coverage here was told about twelve of the
box's sixteen and had no way to notice the other four. ⚠️ **A board note had this as
*three*; it missed `ktp-reports.timer`, which is discussed in the service table above and
still had no row in this one.** ➡️ **So reconcile the table against the live list, not
against a remembered figure**, and scope any grep to this table: `ktp-telemetry-export`
resolved once in this file and the hit was a prose mention 140 lines below, which reads
exactly like a row.

🔴 **AND IT HAPPENED AGAIN WITHIN A FORTNIGHT, WHICH IS WHY THE RULE NOW HAS A TEST RATHER
THAN A PARAGRAPH.** `ktp-install-freshness.timer` (2026-10-13) and `ktp-map-coefficients.timer`
(2026-10-14) both joined `CRITICAL_TIMERS` with a reason written into the array and no row in
this table — each in a change that cited this document — so the list named fourteen timers
while the table described twelve of them. 🔑 **The two directions are not symmetrical and only
one of them is a defect:** a row marked `**no**` for a timer outside `CRITICAL_TIMERS` is the
table doing its job, so the invariant is one-way — **every entry in the list has a row here**,
and not the reverse. ➡️ **Held by `tests/unit/test_alert_coverage_timer_table.py`**, which
parses the array out of the shipped script (dropping its comments, which name units that are
deliberately unlisted) and the first column out of this table, so the next entry added without
a row fails CI instead of being found by a sweep. ⚠️ **`config-tests.yml`'s path filter now
carries this file**, because the guard reads a doc and that job's filter was `scripts/`-shaped:
without it, deleting a row here would skip the only job that runs the guard.

The distinction that matters: `OnFailure=` fires when a unit **runs and fails**.
Nothing fires when a unit **stops running at all**. Five of the incidents in the
table at the top are that exact shape, which is why `CRITICAL_TIMERS` exists.
⚠️ **And there is a third mechanism, which is why two of the rows above distinguish a
failing run from a stopped timer:** the hourly health sweep's generic `failed-unit:` leg
reports any unit left in `failed` state (`FAILED_UNIT_IGNORE` is empty by default and is
empty on the box). It catches a oneshot whose failure PERSISTS — so it covers the weekly
sweep and not a 60-second one.
✅ **A fourth, since 2026-11-12: run-record age.** Units wrapped by
`ktp-run-record.sh` are aged by the same sweep on their newest `runs/*` file, and
`ktp-identity-reconcile` on its own runner's `reports/*`
(`<unit>-run-record=stale` / `unfinished` / `none`; table and thresholds in
[`UNIT_RUN_RECORDS.md`](UNIT_RUN_RECORDS.md) § Who reads the records). It sees what
the other three cannot: a run SIGKILLed past its timeout, and a unit that stopped
being run while its timer is outside `CRITICAL_TIMERS` — `ktp-telemetry-export` is
one, so for that unit this is the only stopped-running leg.

⛔ **`ktp-monday-reminder.timer` is the only one deliberately left out** — a reminder that
fails to arrive is noticed by the people expecting it. 🔻 **That sentence used to read
*"Only `ktp-monday-reminder.timer` is deliberately left out"* of `CRITICAL_TIMERS`, which is
false and was load-bearing:** four other live timers are out of that list too, and nothing
about them is deliberate. **Deliberately excluded and merely absent are different facts, and
this sentence was the only place the difference was recorded.**

Cron-scheduled work is outside both mechanisms entirely:

| Job | Watched by |
|---|---|
| `ktp-data-server-health` (hourly) | **the next run of itself**, via the run ledger (2026-09-17): an aborted or missed run becomes `health-check-aborted` / `health-check-missed-runs` in the following completed run's report. A check that stops for good still says nothing on the box — `KTPAdminBot`#21's stale-state field (merged and deployed, see hole 4) covers it within two hours, the weekly audit gate (2026-09-18) in days |
| `ktp-fleet-audit` (Monday 05:00 ET) | **nothing**; it does refuse to run against a non-git `/opt/ktp-infra` |
| `ktp-tier2-heartbeat` | itself; deliberately a data-server cron so it does not share fate with the GH runner it watches. ⚠️ **Diagnose it with `ktp-tier2-heartbeat.sh --dry-run`.** It alerts on transitions, so a run that saved a verdict computed without the cron file's environment can mask the next real change — the state write is armed by the cron file (or a cron parent) and by `--write`, and by nothing else |
| `ktp-backup-watchdog` | itself; exists because a run that never happens produces no output |
| `ktp-demo-cleanup-auto` (30 min) | **nothing** |
| `ktp-offsite` (Sunday 04:00 / 05:00 / 06:00): DB dumps, demos, AC corpus (bundles **and** weapon-context sidecars since 2026-10-05); and `ktp-lan-offsite` (nightly 07:15): lan-web photos and demo zips | **nothing** — output goes to `/var/log/ktp-offsite.log` and no one is told when a leg fails. ⚠️ The sidecars ride the corpus leg, so a corpus-leg failure now loses both populations' copy for that week, and a missing or empty weapon-context store fails the whole leg before anything ships. The corpus leg (2026-09-25) adds a second blind spot on top of that: it encrypts to a key this host does not hold, so even a clean run only proves ARRIVAL. Nothing scheduled anywhere decrypts, and nothing can be scheduled here to, because that would put a private key on the one host the design keeps it off |
| `ktp-precache-audit-weekly` (Sunday 06:00 ET) | `ktp-data-server-health`, on the newest `/var/log/ktp-precache-audit-*.md` mtime against an 8-day ceiling (7d cadence + a day, so a late run is not a page and a missed Sunday is). Keyed on the report because the audit is silent on a green week, so its Discord post cannot distinguish "nothing to report" from "did not run" |
| `ktp-ac-retention` (04:40 daily) | `ktp-data-server-health`, on the mtime of `/var/lib/ktp-ac-retention/last-success` against a two-day ceiling. The sweep touches that stamp only after every pass finished; its log is written by a run that aborts too, so the log cannot say it worked |
| `ktp-credential-carrier-purge` (Sunday 05:20 ET) | `ktp-data-server-health`, on the mtime of `/var/lib/ktp-credential-carrier-purge/last-success` against an eight-day ceiling. The purge touches that stamp only when `find` finished cleanly in every scanned directory, and exits 1 otherwise |
| `ktp-perf-rollup-daily`, `ktp-spike-digest-daily`, `ktp-soak-verify-*`, `ktp-fastdl-*` | **nothing** |

## Data integrity

| Failure mode | Detected | Alerted | By what |
|---|---|---|---|
| Backup run does not happen | yes | yes | `ktp-backup-watchdog.sh` |
| Backup written but unrestorable | yes | yes | `ktp-restore-test.sh` — restores into a scratch DB and compares |
| Offsite copy missing | yes | yes | `ktp-db-offsite.sh`, `ktp-demo-offsite.sh`, `ktp-corpus-offsite.sh`, `ktp-lan-offsite.sh` — each refuses an empty selection rather than reporting success over one; the corpus leg refuses an empty bundle set and an empty weapon-context store separately |
| Offsite weapon-context copy **stale** (current-version manifest on the far side not the one the run wrote) | yes | **no** | `ktp-corpus-offsite.sh` checks both current manifests on the far side by content after shipping them and fails the run on a mismatch — but nothing watches `ktp-offsite`, so only the log says so |
| Offsite AC corpus or weapon-context sidecars present but **unrecoverable** (wrong recipient, lost identity file) | **no** | **no** | `ktp-corpus-drill.sh` is the only thing that would catch it (it round-trips both populations, including a sidecar rewritten in place), and it runs where a private key is — the operator's machine, quarterly, by hand. ⛔ Do not close this by scheduling the drill on the data server |
| HLStatsX ingest stalls | yes | yes | `hlstatsx-ingest-monitor.py` |
| The AC review digest owes a post and does not make one | yes (2026-11-04) | yes | `ktp-data-server-health.sh`, `ac-review-digest:failed` / `ac-review-digest:loop-silent` — the weekly digest is the only thing that routes the review backlog to a person, and its cadence marker in `ktp_ac_config` advances **only on a delivered post**: every other outcome rolls it back on purpose, so a late session surfaces at the next tick. 🔑 **One marker value therefore means both “nothing to report” and “broken for weeks”, and the service's own log is the only place they differ** — its failure line says in as many words that nobody was told, and nothing read that log on a schedule. The leg counts the failure line over a trailing window (warn 1, clear 1) and separately reports a digest that is overdue with **no outcome logged at all**, which is the loop not ticking. ⚠️ `ktp-ac-api` is `active` through every one of these cases, so the unit rows above cover none of them. ⛔ **Both quiet legs are `unmeasurable`, never a clean zero:** an unreadable marker, and a journal that does not reach back across the window — that journal is size-bounded, not time-bounded, so the floor is derived per run rather than assumed. ⚠️ The three log literals are a contract with the API's digest service; a reword there makes this blind in the quiet direction, which is why `tests/unit/test_health_review_digest.py` pins them |
| Tier 2 suite goes quiet | yes | yes | `ktp-tier2-heartbeat.sh` |
| Perf spike signatures | yes | yes | `ktp-profile-aggregator` → MySQL → Discord, `posted_alert` dedup |
| Stats daemon rejecting the fleet's capture events | yes | yes | `ktp-data-server-health.sh`, `capture-loss:<event_type>` — trailing 24h per event type from `ktp_capture_health`, warn 5% / clear 2%, floor 200 received. Added after the 09-02→09-08 loss went six days unnoticed. ⛔ **This leg is an average and cannot see one bad half** — that is what the next two rows are for |
| **One match-half** loses its events, on a day that otherwise looks fine | yes (2026-10-07) | yes | `ktp-data-server-health.sh`, `capture-half-loss` — worst `(half, event_type)` in a trailing 24h by `emitted - daemon_accepted` over `emitted`, floor 200 emitted, one constant key with the half named in the body. Scored against the producer's own `emitted`, not against `daemon_received`, so a half that arrived as nothing scores 100% instead of 0/0. ✅ **FIELDED — verified 2026-10-12 by md5, not by a ledger**: `/usr/local/bin/ktp-data-server-health.sh` is `dce19827a34941ba1bf82b4dd4c73c38` / 84,274 bytes, byte-identical to this repo's blob at `ce8989a`, and carries both leg names (controls: `health_state` 5 lines, two nonsense tokens 0). ✅ **And the reducer is demonstrated against a real lost half** — see § Capture loss, the 2026-10-12 determination. ⚠️ **Warn 50 / clear 25 are now MEASURED-BRACKETED rather than guessed, and the band between them is empty** — of 6,325 `(half, event_type)` streams over 200 emitted in the trailing 30 days, 4,354 sit at exactly 0% loss, 1,637 under 1%, 271 between 1 and 5%, **12 between 5 and 25%, ZERO between 25 and 100%, and 51 at exactly 100%**. So warn 50 sits in a gap nothing has ever occupied, and the distribution is bimodal rather than continuous: picking a number inside the gap is an operator preference, not a measurement problem |
| A match-half **never reconciles at all** (health rows missing, not rejected) | yes (2026-10-07) | yes | `ktp-data-server-health.sh`, `capture-half-unreconciled` — `ktp_capture_manifests` rows with no `ktp_capture_health` row after a 180-minute grace, warn 1. No rejection rate can see this: a missing row is not a 100% rate, and health rows travel the same one-way UDP path as the events. ✅ **FIELDED, same md5 as the row above.** ⚠️ **Known false positive**: an abandoned half (map change mid-half, `.forcereset`, crash) never sends health either. Measured 2026-10-12: **one** such half in the last 30 days (2026-09-18), so the false-positive rate this leg actually carries is about one a month, not a daily page |
| A total-loss half is detected and its **cause** is not named | yes (2026-11-05) | yes | `hlstatsx-ingest-monitor.py`, `check_capture_total_loss` — the row above pages on the loss and says nothing about why. Nine halves between 2026-08-26 and 2026-10-24 were detected and left uncaused: `capture-half-loss` scored the 10-24 one at *"100% of 5729 position events lost"* and took fourteen keys down at 19:17:09, the hour the half ended. 🔑 **The cause is one comparison away and no surface made it** — the half's own marker stamp against the `ktp_matches` interval the daemon resolves it against. `doEvent_KTPMatchStart` upserts on `(match_id, half)` and refreshes neither `start_time` nor `end_time`, so the second run of a (match_id, half) inherits the first run's window and every event-time-gated stream drops with *"found 0 event-time match intervals"*. ⚠️ **Floor is two totally-lost streams, measured not chosen**: over all 1,713 half-groups the distribution is 1,704 at zero, exactly one at a single stream, then 4, 5, 5, 10, 11, 12, 12, 13 — the lone 1-stream group is a one-second boundary race worth one event. ⚠️ **Reused ids are refused since KTPMatchHandler 0.10.180 (fielded); a REPLAYED half is not refused by anything**, and the finding cannot tell the two apart -- both stamp after their own interval and take the same branch -- so this is not a check for a closed defect. Fielded: the installed `/usr/local/bin/hlstatsx-ingest-monitor.py` matches a commit that carries it (see [LIVE_SCRIPT_INVENTORY.md](../LIVE_SCRIPT_INVENTORY.md)) |
| A half rejects **part** of its capture as outside its interval (late-stamped start), or frag/damage events never reach the daemon | yes (2026-11-11) | yes | `hlstatsx-ingest-monitor.py`, `check_capture_partial_rejection` (*found 0 event-time match intervals* on more than one go-live snapshot: >50 rows or >3 streams, total-loss halves excluded) and `check_capture_sequence_gaps` (an open `sequence_gap_count` of 3 or more on one `frag`/`damage` half-stream pages; 1-2 is a `??` warning that leaves the exit code at 0, `--gap-warn-max`). Interim until `KTP_MATCH_START` carries `event_epoch`. Fielded: the installed `/usr/local/bin/hlstatsx-ingest-monitor.py` matches a commit that carries it (see [LIVE_SCRIPT_INVENTORY.md](../LIVE_SCRIPT_INVENTORY.md)) |
| A match-half's events are **refused with no reason recorded** (loss visible, cause unrecorded) | yes (2026-10-20) | yes | `ktp-data-server-health.sh`, `capture-half-reasonless` — `(half, event_type)` streams in a trailing 24h with `daemon_rejected > 0` and `rejection_reasons` NULL or empty, warn 1, up to three named in the body. This was the estate's whole state until migration 044 and `afraznein/KTPHLStatsX`#166: every rejection site computed the reason as its dispatch status string, tested it to decide the marker was refused, then discarded it, so a lost half was pageable and not diagnosable. ⚠️ **Measured 2026-10-20 read-only, which is what makes the warn reachable:** of 623 rejecting streams written before the 10-13 17:40 ET daemon swap, **623 carry no reason — the leg would have fired on every one of them**; of 49 written after, **0** do, and no non-rejecting row carries a reason either. Pre-044 rows stay in the table, so the trailing window is what keeps this quiet, not a floor. ⛔ **Its query is deliberately separate from the two rows above** — folding the 044 column into theirs would let a missing column fail the loss leg, and the reason for a loss must not be able to hide the loss; when the column is absent this leg prints that it is BLIND and latches nothing. ⚠️ **It also puts the cause on the page**: the hourly line names the reason behind the most refused events, which the `capture-half-loss` detail still does not |
| Hits stop turning into damage (registration regresses) | yes (2026-09-18) | yes | `ktp-data-server-health.sh`, `hitreg-reg` — clean live-enemy trace hits vs `ktp_damage_events` within 300 ms, per finished 12-man half in `ktp_hitreg_quality` (KTPHLStatsX 036), trailing 48h, warn 10 / clear 5 per thousand missed, floor 300 hits. Measured normal 0–2. `hitreg-reg=stale` when 12-mans ran for 7d and none was scorable — the watcher saying it has gone blind, not a clean 100%. Lane B runs the same predicate pre-deploy (`check_hit_registration`) |
| AC evidence bundle upload aborted before the API saw it | yes (2026-09-23) | yes | `ktp-data-server-health.sh`, `ac-upload-abort` — a request on `/api/session/upload` that nginx answered itself (`urt=-`) with a 4xx/5xx, over a trailing 6h of `api.ktpdod.com.access.log`, warn 1. The discriminator is `urt`, never the status: a 400 the API produced carries a duration and is a rejected bundle, not a lost one. `ac-upload-abort=unmeasurable` fires when the window holds lines with no `rt`/`urt`/`rl` — the fields only exist from the 2026-09-16 `log_format` change, and a rotated file from before it scores 0 aborts out of real traffic. ⚠️ An abort is not by itself a lost bundle: the client keeps a retryable failure staged and re-offers it at the player's next login (`PendingUploadStore.cs`), so look for a later successful upload of that session before calling one lost |

---

## Capture loss — the 2026-10-12 determination

The 10-07 card asked which of three mechanisms had returned — UDP lines lost
between game host and daemon, correlation failure, or producer drop — and said
the discriminator was whether the shortfall equals the sequence-gap count.
**Run against the rows, that discriminator PARTITIONS the loss rather than
naming it, and the answer is none of the three.** Measured read-only on
`hlstatsx` 2026-10-12, over every half in the last 60 days at or above 50% loss.

**There are exactly two mechanisms in that population, and they are not the same
fault:**

- **Class A, "arrived as nothing".** `daemon_received = 0`, so the whole stream
  was lost before the daemon saw it. 60 halves, every one between 2026-08-31 and
  **2026-09-18**, and none since — 24 days quiet against a table whose newest
  row is 2026-10-12. This is the class `capture-half-loss`' `emitted`
  denominator exists for: the ratio `rejected / received` is `0/0` here and the
  old floor discarded the row.
- **Class B, rejected AFTER full receipt — this is the one that returned.** The
  daemon got the stream and refused it. Eight halves: `1.3-rdy-DAL1` h1+h2
  (09-02), `1.3-6755-DAL1` h1 (09-07), `1.3-6904-NY1` h1 (09-26),
  `1.3-confirm-NY1` h1+h2 (09-29), `1.3-confirm-ATL1` h1+h2 (10-06) — 87% to 92%
  loss, on three different hosts over five weeks, most recently 2026-10-06.

**All three of the card's candidates are ruled out for Class B, by measurement:**

| candidate | measured on `1.3-confirm-ATL1` h1 | verdict |
|---|---|---|
| producer drop | `dropped = 0` on all 17 event types; `attempted = enqueued = emitted` on every row | ruled out |
| UDP transit loss | `emitted - daemon_received = 16`, and `SUM(sequence_gap_count) = 16` — the shortfall equals the gap count exactly, at 0.13%, in line with migration 035's ~0.1% baseline | fully accounted for, and 700× too small to be the fault |
| correlation failure | `correlation_failure_count = 1,869` against `daemon_rejected = 11,700` | **16% of it only** |

**What it actually is: a rejection partitioned cleanly BY EVENT TYPE, identical
across all eight halves.** Five types are always accepted — `break`, `damage`,
`flag_position`, `flag_state`, `frag` — and every extended type is always
rejected: `assist`, `life`, `move`, `position`, `shot` with no reason recorded at
all, and `duel`, `grenade_entity`, `grenade_throw`, `objective_attempt`,
`player_state`, `score` with `correlation_failure_count` set. Eleven rejected
types, which is where the card's *"eleven event types"* comes from. ✅ **Control:
`1.3-6986-ATL1`, a healthy half on the SAME host 40 minutes after
`1.3-confirm-ATL1`, has 0 rejections across 16 of 17 types** — so the host, the
daemon process and the network were all fine; the half was not.

🔑 **A partition that stable is a contract disagreement about which event types
are admissible for that half, not a transport or correlation event.** The
`correlation_failure_count` subset is a consequence rather than a cause: those
are the types carrying a player or entity reference, which cannot resolve once
the half is not admitted.

⛔ **Two hypotheses tested and REFUTED, so nobody re-runs them:**

1. *"A reused test `match_id` has no matching `ktp_matches` row."* It is true that
   `1.3-confirm-<SERVER>` is a fixed per-server id reused on every confirm-flow
   test — `ktp_matches` holds one pair per server, all dated January to July, so
   the October confirm halves correlate against a February match on a different
   map. **But `1.3-6755-DAL1` h1 and `1.3-6904-NY1` h1 both have same-day
   `ktp_matches` rows with the correct map and show the identical partition.**
   The stale row is a coincidence of which halves got tested, not the cause.
2. *"The resend repair never ran."* `repaired_count` is 0 on six of the eight
   Class-B halves and 9 and 14 on the two 10-06 ones — so the repair ran and did
   almost nothing, which is consistent with it targeting transit gaps rather than
   rejections. It is not the missing leg.

⚠️ **AND THE SCHEMA CANNOT FINISH THIS ANSWER, WHICH IS THE THIRD DEFECT HERE.**
`correlation_failure_count` is the only reason column `ktp_capture_health` has,
and it explains 16% of the rejections. The remaining **9,831 of 11,700 are
rejected with every reason column at zero**, there is no rejection-reason table
in `hlstatsx` (`SHOW TABLES LIKE 'ktp_capture%'` returns exactly
`ktp_capture_health` and `ktp_capture_manifests`; `LIKE '%reject%'` returns
none), so **the loss is visible and its cause is unrecorded.** Naming the
rejection reason per type is owed on the daemon side; until it lands, this
determination is as far as the rows can be taken.

---

## Holes

Ranked by what they would cost during Season 10.

1. ~~**No disk or inode alerting on the five game hosts.**~~ Closed in the repo
   2026-09-18: a disk leg in the per-minute `ktp-fleet-health.sh`, same
   thresholds and deadband as the data server. ~~**Open on the fleet** until the
   changed script is rolled to all five hosts.~~ **Closed on the fleet too —
   measured 2026-11-07, read-only, on all five hosts at once:**
   `/home/dodserver/ktp-fleet-health.sh` is md5 `59b77b0d2f996d341bff90fd0cff581a`
   on every one of them, **byte-identical to this repo's
   `monitoring/fleet-health/ktp-fleet-health.sh`**; one `ktp-fleet-health`
   line in each `dodserver` crontab (haystacks 8–12 lines, nonsense-token
   control 0); and the state file's mtime was **2026-11-07 01:08–01:09 on all
   five**, so it is provably running rather than merely installed.
   ⚠️ **Judge this by the state mtime, never by the crontab line** — a cron
   entry proves the schedule, not the run, which is the distinction hole 4 is
   about. ⛔ **Do not re-file this as open on the fleet.** It read open here for
   seven weeks after the roll, because closing the repo half and closing the
   fleet half are two acts and only the first leaves a commit.
2. ~~**`CRITICAL_TIMERS` is three entries against ten timers.**~~ Closed
   2026-09-16: all ten live timers bar the Monday reminder are listed.
3. ~~**`ktp-admin-bot` and `ktp-frag-diag-tail` have no detection path at all**~~
   Ruled not critical, 2026-09-18. Not a hole; a decision.
4. ~~**The hourly health check and the weekly fleet audit cannot report their
   own silence.**~~ Closed: both external detectors are live. The hourly check
   keeps a run ledger, so the next completed run raises `health-check-aborted`
   (naming the line it died on) or `health-check-missed-runs`; a check that
   stops for good is caught by `afraznein/KTPAdminBot`#21's stale-state field,
   which flags `/var/lib/ktp-data-server-health.json` once no run has completed
   for two hours, and in days by the weekly audit gate (2026-09-18), which
   triages a state file older than 6h and any item open more than 3 days — the
   ten-day identity-reconcile shape that presence-reporting alone never surfaced.
   ⚠️ **This entry said the #21 field was "merged, not deployed" for weeks after
   it was deployed.** Measured 2026-11-10: `/opt/ktp-admin-bot/ops_alert_state.py`
   on the data server is byte-identical to `KTPAdminBot` `origin/main` (md5
   `e21c26fc9307dad44ba2a601c1611631`, installed 2026-10-14) and `ktp-admin-bot`
   is active. Derive it the same way rather than trusting this sentence:
   `md5sum /opt/ktp-admin-bot/ops_alert_state.py` against the blob on `main`.
   ⛔ **Out of scope, not a residue of this hole:** both detectors run on the
   data server, so a box that is down takes them with it. That is host liveness,
   which no detector on the host can report.
5. ~~**`ktp-restart-drift.py` runs on no schedule.**~~ The schedule half is
   false, and has been since the weekly audit became a workflow.
   `.github/workflows/fleet-audit.yml` runs it every Monday
   (`cron: "0 9 * * 1"`) as the `restart_drift` step, and `fleet-audit-gate.sh`
   reads the result on two legs rather than printing it: a CHANGE in what the
   check reports (`DRIFT:` / `UNREACHABLE` lines diffed against
   `ktp-restart-drift-ci.txt`), and the check failing to complete at all, which
   it keys on the absence of a `^hosts reached:` line — a broken check and a
   clean fleet both produce no findings otherwise. ⚠️ **It runs from the CI
   checkout and is not expected on the box**; that is the point of moving the
   audit into a workflow, since `/opt/ktp-infra` never pulls, so a `find` for it
   under `/usr/local/bin` returning nothing is the design and not a gap.
   ⛔ **Do not re-file this as an alerting hole.** The hole was "nothing runs
   it", and something does. **What this entry no longer says anything about is
   whether a divergence is currently REPORTED** — that is the audit's output,
   not this file's: read the newest run's `restart-drift.txt` artifact.
6. **Narrowed 2026-09-21, not closed: an age is only as old as the watcher that
   stamped it.** `since` in `/var/lib/ktp-data-server-health.json` is the first
   run of the health check that *saw* an item — a detection date. `systemctl
   --failed` only became a producer on 2026-09-16, so the identity-reconcile
   outage that began **2026-09-08 09:01:53** was stamped **2026-09-17 01:17:03**
   and the weekly gate aged it at **4 days against a 3-day threshold for a
   13-day fault**. The under-count is silent and runs the wrong way: a fault
   older than its watcher can sit under any threshold keyed on `since`
   indefinitely, and the two dates agreeing proves nothing because nothing ever
   compared them. The check now also writes **`fault_since`**, an onset taken
   from systemd's `InactiveEnterTimestamp` for `failed-unit:` items, clamped to
   `since` and carried forward so it only ever moves *earlier* — which makes the
   state file the only home for an onset that outlives journald (~2 days here)
   and syslog rotation (~1 week). `fleet-audit-gate.sh` and support-web's
   incidents list both age off it when present and fall back to `since`.
   **Sparse by design:** no other item class has a durable onset signal, and an
   absent entry means "nothing knows", never "no fault". Still uncovered — a
   periodic unit that fails, stays failed and fails *again* resets systemd's
   stamp, so the onset is a lower bound until this file has carried it once.
   The 09-08 date above was recovered from `syslog.4.gz` and exists nowhere the
   check can read.
7. **Partly closed 2026-09-23: an nginx log level is an alerting decision nobody
   made.** `ac-upload-abort` now reads the class that cost six evidence bundles.
   What stays open is the shape rather than the case: **every vhost on this box
   logs at the default `error` level**, so "client prematurely closed
   connection", "upstream prematurely closed" and the rest of the `info` tier are
   discarded at write time on all of them. `api.ktpdod.com.error.log` being 0
   bytes since 2026-07-18 reads as clean operation and means only that nothing
   loud enough to clear the level has happened. The access log rescued this one
   because `ktp_timed` happens to carry `urt`; **no other vhost logs `urt`**, so
   the same failure on `hud.ktpdod.com` or `admin.ktpdod.com` is still invisible
   in both logs at once. Raising a vhost to `info` is not the answer on its own —
   it is a disk-growth decision, and `ktp-data-server-health.sh` watches
   `/var/log` growth for the reason in its own comment.

   **Measured 2026-09-24, and now measured every run.** The shape is **22 server
   blocks, 1 covered, 21 not** — and the covered one is the `:443` half of the
   upload vhost. Its own `:80` twin inherits the shared `access.log` and
   `combined`, so **coverage is a property of the server BLOCK, not the
   `server_name`**: judging by name would report that vhost covered and hide the
   half that is not. Three `error_log` directives exist in the whole effective
   config and **none carries a level token**, which is what "every vhost logs at
   `error`" means concretely.

   Two further couplings, both of which make a silent zero cheaper than it looks.
   `log_format ktp_timed` is declared **inside the upload vhost's own file**; that
   works only because `sites-enabled` is included within `http{}`, so a second
   vhost adopting the format would depend on the first still being enabled.
   And `grep -r` over `sites-enabled` **does not follow symlinks** — most vhosts
   there are symlinks — so a survey done that way finds a fraction of the config
   and reads as complete. Derive from the effective config instead:

   ```bash
   nginx -T | grep -cE '^[[:space:]]*server[[:space:]]*\{'   # blocks, not files
   ```

   `ac-upload-abort` now carries this itself: the covered/uncovered split is in
   the hourly report line with the uncovered blocks named, and
   `=coverage-regressed` fires if a log in `AC_UPLOAD_URT_LOGS` stops resolving to
   a urt-capable format or stops being written at all. The gap above is printed
   and never alerted — an item that can only clear by editing nginx would latch
   down forever — but losing the *one* log the detector reads is a regression that
   nothing else catches: `=unmeasurable` only speaks while the window holds upload
   lines, and on a quiet night `scanned` is 0.
8. **Upload *volume* is unwatched.** `ac-upload-abort` counts uploads that failed,
   and cannot see uploads that never started — a client-side regression, a DNS
   change or a dead uploader all read as a quiet, healthy zero. Deliberately not
   built here: a naive floor would fire every weekday morning. It needs a
   seasonal baseline, which is `ktp-telemetry-export` territory.

### Open right now

`ktp-identity-reconcile.service` has been **failed since 2026-09-08 09:01:53
EDT** — six days as of 2026-09-14. Its `OnFailure=` alert *did* fire
(`ktp-systemd-alert@ktp-identity-reconcile.service.service`, `Result=success`,
same timestamp), so this is not a detection failure. The alert was delivered and
the unit is still failed.

That is §2.2 of the infra research handover stated as a live case rather than a
hypothetical: alerts land in a channel, nothing tracks open-versus-resolved, and
a fired alert with no acknowledgement is indistinguishable from a handled one.
The failure reason is not readable without journal access
(`krodssh` is not in `adm` / `systemd-journal`).

**And by 2026-09-14 it was not readable with journal access either.**
`journalctl -u ktp-identity-reconcile` returned `-- No entries --`: journald
here holds about two days against a weekly unit. This unit's stdout *is* its
report — it prints its `CRITICAL` lines and exits 1 to raise them — so rotation
destroyed the findings themselves, not a trace of them. **The alert having fired
is what makes that survivable**, and only by luck: the embed reached Discord,
and `ForwardToSyslog=yes` left a second copy in `/var/log/syslog.2.gz`, which is
where the 09-08 findings were recovered from. Neither is an archive — syslog's
own stanza is `rotate 4` with a `maxsize 1G` trigger firing every couple of days
here, so that copy expires within about a week of the run.

Fixed at the shared layer rather than in this unit, per the standing rule in
[`OBSERVABILITY_PLAN.md`](../../OBSERVABILITY_PLAN.md) (§ no new alerting
implementations): `ktp-systemd-alert` now appends every capture to
`/var/log/ktp-systemd-alert.log` before it attempts the POST, so a suppressed
alert, a relay outage and a rotated journal all still leave the output on disk.
**Read a failed unit's output there first** — the journal is the copy that expires.

## Unverified

These need the live fleet and could not be answered from a workstation —
`dodserver@` refuses the workstation key on all five hosts, `krodssh` holds no
private key, and `sudo` on the data server needs a password. The access model,
and why the weekly audit is the only path that reaches the fleet today, are in
[`FLEET_AUDIT_ACCESS.md`](FLEET_AUDIT_ACCESS.md).

1. Do the five game hosts carry a local disk/inode check this repo does not
   track? Hole 1 assumes not.
2. ~~Is the LinuxGSM tmux patch currently in place on all 24 instances, and which
   LinuxGSM version is each host running? `ktp-monitor-patch-check.sh` answers
   this in one read-only sweep; it has not been run against production.~~
   **It was run — 2026-10-12, clean on 24/24, recorded in
   [`OBSERVABILITY_PLAN.md`](../../OBSERVABILITY_PLAN.md) § Re-measured 2026-10-12.**
   ⛔ **Point-in-time, NOT standing, and that is the whole reason this entry is
   rewritten rather than struck:** `./dodserver update-lgsm` overwrites the
   patched file, so a clean sweep expires at the next LinuxGSM update. The
   standing cover is `audit-fleet-drift.py` parsing that script in the weekly
   workflow; a hand run only corroborates it. ➡️ **Re-derive before relying on
   it; do not read the 10-12 result as today's state.**
3. ~~Which Discord channels receive which alerts today?~~ **Answered 2026-09-15**,
   measured against all five game hosts and the data server: the full producer →
   channel table is in [`ALERT_ROUTING.md`](ALERT_ROUTING.md). Seven producers
   share `#ktp-crashes` (`1497957091107668070`), one of them — the admin bot's
   `ops_alerts` cog — posting through the Discord gateway rather than the relay,
   and `ktp-fleet-health.sh` on the game hosts posting to a raw webhook that no
   relay-side change reaches. **Still open: does anyone have notifications on
   outside working hours?**
4. What is the on-call expectation? The failed unit above suggests the honest
   answer is "whoever notices", which is worth stating explicitly rather than
   leaving as an assumption each person makes differently.

## Keeping this true

This document is a snapshot and will rot the way `expected-sysctls.conf` did
when a key went missing from it — silently, reading as coverage. The habits that
keep it honest:

- Adding a unit or a timer to the data server means adding a row here in the
  same change, with its detection path named. "It has `OnFailure=`" is a
  complete answer; "nothing" is also a complete answer, and a legitimate one.
- A row says who is *told*. Whether the run's findings are still readable next
  week is a separate question, answered once in
  [`UNIT_RUN_RECORDS.md`](UNIT_RUN_RECORDS.md) — a dated file per run under the
  unit's `StateDirectory=`. ⚠️ **A `Type=oneshot` unit with no
  `TimeoutStartSec=` makes a row here untrue in a third way**, on top of the two
  in the matrix legend: systemd disables the start timeout for `oneshot` by
  default, so a wedged run never exits, `OnFailure=` never fires, and the row
  reads *alerted* about a unit that has silently gone quiet. Measured
  2026-10-07: nine `Type=oneshot` units in `scripts/systemd/`, zero of them
  setting it → **closed 2026-10-09: every `Type=oneshot` unit in the repo now
  either sets `TimeoutStartSec=` or carries a `# no-start-timeout: <reason>`
  line, held by `tests/unit/test_oneshot_start_timeouts.py`.** ⚠️ **That
  2026-10-07 sweep was scoped to `scripts/systemd/` and oneshots live outside
  it**: `scripts/ktp-systemd-alert@.service`,
  `scripts/ktp-map-coefficients.service` and the pre-move
  `scripts/ktp-hlstatsx-ingest-monitor.service` were all unbounded and none was
  in the denominator, so a fix aimed at the directory missed precisely the units
  that had never moved into it.
- 🔴 **A wedged `oneshot` reads green on three legs at once, which is why it is
  a coverage fact and not a unit-file detail.** `activating` is not `failed`, so
  the `failed-unit:` producer does not see it; the TIMER stays `active`/`enabled`
  while refusing to re-trigger a job that never finished, so the
  `CRITICAL_TIMERS` leg does not either; and `OnFailure=` needs an exit.
  ⛔ **So never read a `CRITICAL_TIMERS` row as cover for the service it
  starts** — the row is true about the timer and says nothing about the run.
  `ktp-hltv-liveness` was the sharp case: the watcher built after the 9h48m
  `Proxy::Init` outage posted through `curl` calls carrying no `--max-time`, on
  the path it takes only once something is already wrong, and its own wedge
  would have been invisible to every leg above. Its bounds are in the script now
  — the pattern below, not the exemption.
- 🔴 **A bound on the UNIT is not a bound on the alert, so a producer needs both.**
  `TimeoutStartSec=` kills a wedged run without saying anything, which leaves the
  matrix reading *alerted* while nothing was delivered. The bound has to live in
  the script as well, where a failed send can still be reported.
  `ktp-hltv-liveness.sh` is the worked example: its relay POST and its per-proxy
  `systemctl is-active` are both bounded, and a fault it detected but could not
  report exits **4** — deliberately outside that unit's `SuccessExitStatus=0 1 2`,
  because a forgiven exit would leave the fault with no surface at all.
- 🔴 **BUT A FAILED UNIT IS A SURFACE WITH A DUTY CYCLE, AND ON ITS OWN IT IS
  MOSTLY BLIND.** ⛔ **Do not count `exit N` as coverage without comparing the two
  cadences.** `ktp-hltv-liveness` runs every **5 min** (`OnUnitActiveSec=5min`) and
  has **no `OnFailure=`**; the next run that exits 0/1/2 clears the failed state;
  and the only leg that reads `systemctl --failed` is this sweep's `failed-unit:`
  producer, on an **hourly** cron at **:17**. So the exit is seen for a relay
  outage that outlives the hour, and **missed for the single refused POST** — which
  is the common case and the exact case `--fail` exists to catch. 🔑 **The fix is
  the renamer's, not a louder exit: a durable latch.** The check writes
  `LAST_SEND_FAIL=<epoch>` into `/var/lib/ktp-hltv-liveness/state` and **does not
  clear it on a later success**, and this script reads it (`LIVENESS_SEND_FAIL_SEC`,
  6h) and emits `hltv-liveness-page=undelivered`. The window outruns the hourly
  sample by design and self-clears so the item cannot go perpetual. ⚠️ **The exit
  is still worth keeping** — it is the only immediate signal — but it is the weaker
  half, and the `CRITICAL_TIMERS` row for the timer is cover for neither: that
  service is in no allowlist.
- **A unit-failure alert that could not be posted has the same shape.** `ktp-systemd-alert.py`
  exits non-zero, but it runs as the `OnFailure=` unit, so nothing reads that exit. It appends a
  line to `/var/log/ktp-systemd-alert-failed.log`, and this script emits
  `systemd-alert-page=undelivered` while that file is non-empty and was written in the last six
  hours (`SYSTEMD_ALERT_FAILED_SEC`). The capture itself is in `/var/log/ktp-systemd-alert.log`.
- ⚠️ **A send that returns success is not a send that arrived.** `curl -s` exits
  **0** on an HTTP error, so without `--fail` a page the relay refused is recorded
  as sent and whatever cooldown the producer keeps is consumed on a message nobody
  received. ⛔ **Do not read a producer's exit 0 as delivery** unless it checks the
  outcome. ⚠️ **`--fail` and `-w '%{http_code}'` are NOT equivalent, so do not
  treat them as interchangeable:** `--fail` keys on **≥400 only**, so a **3xx exits
  0 with nothing delivered** — the same defect one status class over. Every other
  outcome-checked producer here uses `-w '%{http_code}'` with an explicit 2xx test,
  which is strictly stronger.
  ⚠️ **BOUNDED and OUTCOME-CHECKED are two properties, and most producers have
  exactly one — do not audit for them together.** Outcome-checked, via
  `-w '%{http_code}'` and a non-2xx branch that refuses to save state:
  `ktp-data-server-health.sh`, `ktp-demo-retention.sh`, `ktp-install-freshness.sh`,
  `ktp-tier2-heartbeat.sh`, `ktp-render-banlist.sh`. Bounded: only
  `ktp-render-banlist.sh` (`-m 15`) and `ktp-hltv-liveness.sh`. 🔑 **So the
  delivery check is already widespread and the TIME bound is the thin one** — the
  reverse of how the line above reads if you take it as one test.
  The producers that are neither, and post fire-and-forget, carry the full defect
  today: `hltv-restart-all.sh` — the only other thing that alerts on HLTV at all —
  and `ktp-backup-watchdog.sh`, which prints `(alert sent)` whatever the relay
  answered. *(The data-server kernel-reboot pair, which also posted with
  `|| true`, was deleted from this repo on 2026-12-02 as spent; its timer is
  disabled on the box.)*
- Every incident that reaches this estate should end with a row in the table at
  the top of this document. That table is the argument for the whole file: five
  entries, five checks that exist now, and each one built after the outage that
  motivated it rather than before.
