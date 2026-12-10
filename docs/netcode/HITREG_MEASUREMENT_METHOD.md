# What "registers better" means: a measurement method

**Status: proposal.** Nothing here is approved. The operator has to approve the metric and the
decision rule before any server setting changes for a hit-registration test, and no server setting
changes before **2026-12-15**, after the season final. Every read described here is read-only.

## Why this exists

Several tuning ideas are queued: a lower tick rate, a different pacing mode, tighter client rate
locks. Each one will be argued for by someone who thinks hits "felt better". Before changing anything
we need one number that can say "this arm registered more of the same people's shots", with controls
that can catch a fake result. This document is that definition. It is written to be argued with before
the first test, not after.

## The metrics we are not using

- **HLStatsX hits/shots.** That is accuracy. It moves with skill, weapon, map, opponents and role, so a
  registration change cannot be read off it. It also has no counterfactual: a shot the player saw land
  and the server called a miss counts the same as a real miss.
- **`ktp_hitreg_quality`.** It checks that a clean server-side trace hit turns into a damage row. That is
  pipeline integrity, and it sits at about 99.96%. It stays as a guardrail, not an endpoint.
- **Rewind fields (`rw_depth`, rewind reach, `tgt_shift`).** They cannot see server frame loss. A frame
  that runs late makes the measured latency longer by the same amount it makes server time later, so the
  rewind target does not move. On the one map where the fleet loses about 40% of its frames in play, the
  rewind fields and the quality score were the same as on every other map. A tick or pacing test judged
  on these fields will report "no effect" whatever actually happened.

## Primary metric

**Within-shooter registered-hit share, compared between arms inside the same period.**

- **Cell:** one shooter, one hitscan weapon, one arm, one period, from finished competitive halves with
  at least 8 shooters. Hit share is hitscan damage rows divided by hitscan shots.
- **Contrast:** arm difference in hit share for the same shooter and weapon in the same period, weighted
  by nA·nB/(nA+nB), then combined across periods. The confidence interval comes from a bootstrap over
  shooters, never over shots. Skill cancels inside each pair; what is left is the arm's effect on how
  often the server credits the same person's shots.
- **Period-blocked, not pooled.** Pairing a shooter's arm-A shots from one week with arm-B shots from
  another lets weekly drift into the answer. On the last A/B the pooled read was less than half the
  period-blocked one on the same data. Report the blocked result as the answer.
- **Sign convention:** report B − A, where A is the status quo, so a positive number means the change
  registered more.

This is the method that settled the `sv_unlag_estimator` A/B in November (the estimator arm registered 0.54 pp fewer, period-blocked, CI
entirely below zero, so the estimator was switched off). The cell query and paired script live in the
server-config repo under `analysis/`.

What it does not give: an absolute registration rate. It answers only "did this change move how often
the same people's shots register", which is the question every queued item asks.

## Controls

| Control | Rules out | How |
|---|---|---|
| Placebo split | An imbalance between the two instance sets that was there before any change | Run the full analysis on the planned split over an untreated recent period. It must straddle 0. Read-only. |
| Manipulation check | "No effect" because the change never reached the server | Per arm and period, confirm the intended setting from telemetry (fps p50 and stddev for tick) or a launch-line sweep (pacing). 100% of arm halves, 0 leakage. |
| Guardrails | Breaking something while chasing half a point | `ktp_hitreg_quality` ≥ 99.9% per arm and period with no half under 99%; no new crash cores; door timing unchanged on door maps. |
| Mechanism (secondary) | Explains a result, never decides one | fps p50/min, spike counts, client ack/arrival gap percentiles, update rate, rewind reach and clamp. |

## Sample size and stopping

The estimator A/B reached a minimum detectable effect of about 0.5 pp (about 2.5% relative on a 20% hit
share) with roughly 100 to 120 shooters and about 220k to 260k paired shots per arm over two one-week periods,
in season. Off-season volume will be lower, so:

- Stop by **exposure** (paired shots per arm per period, or the running MDE reaching 0.5 pp), not by date.
- At most two looks, each at α ≈ 0.03.
- Write the decision rule down before the first look (see below).

**Decision rule.** Adopt a change only if the period-blocked CI is entirely above 0, both periods agree
in sign, the guardrails are clean and the manipulation check passed. Otherwise keep the status quo.

## Optional validation lane: the client's view

Nothing server-side records what the player saw. The only direct record is a POV demo recorded on the
client, which holds the entity states it received and the view angles at each shot; HLTV demos cannot do
this. A small volunteer lane (two or three regulars recording POV demos on both arms during scrims) would
check that the server-only metric tracks what players experience. It needs a parser and the players'
consent. It does not gate the start of any test.

## Instance selection

The last A/B lost much of its power because a third of its instances hosted no competitive half and one
instance hosted half of all halves. Pair instances inside a host that actually hosts matches (NY
27015/27016 first, then Atlanta and Dallas), cross over at a nightly restart, keep Chicago (a VPS) out or
in its own stratum, and exclude or stratify `dod_catania_a3` (below). Arm sets come from an operator
ruling encoded in a script, never a typed list.

## The queued experiments, in short

**Achieved tick today.** `sys_ticrate` is a frame-rejection gate, not a loop rate. The loop runs on the
`-absgrid` 1 ms grid, so 1000 fps is the ceiling, and the 1500 setting exists so the gate never rejects a
grid frame. Measured over four weeks, the median in-play rate is 999.6 fps on every instance. "Set to
1500, gets about 1000" is the design, not lost frames.

**500 against 1000.** The real comparison is a steady 500 against a steady 1000. The prior is close to
null: rewind history is the per-client snapshot ring written at 100 Hz either way, and 100/s updates still
fit 2 ms frames exactly. The test arm would be `sys_ticrate 667` (a 1.5 ms gate on the 1 ms grid, so every
second tick passes), **not** `sys_ticrate 500`, which is the rejection regime that once produced a ragged
690 fps at a nominal 1000. Both are predictions from the gate arithmetic, so one idle instance has to be
measured first. Memories of 500 feeling better most likely date from the old Windows hosts, which differed
in more than tick rate.

**Does `-pingboost 2 -absgrid` drop frames, and does that cost hits?** In play, outside one map, there is
no material frame loss. The exception is `dod_catania_a3`, which runs at about 590 fps in matches because
of the send phase (spread across many clients, so not one player), not because of pacing. That is a map
problem to investigate on its own. Frame loss reaches the player through uneven update spacing, which no
field records per shot today; answering this at shot level needs an additive engine field (frame gap at
the frame that processed the shot, and per-client send spacing). A pacing-mode canary comes only after
that shows an effect.

**Tighter client rate locks.** `cl_updaterate` and `rate` are already effectively fixed (100 to 102 all
deliver 100/s on the 1 ms grid). The one lever with a measured spread is client packet rate: about a
third of in-play samples run under 90 packets/s, most likely from `cl_cmdrate` set equal to `fps_max`. A
range check cannot express that relation, so the first step is a read-only within-player comparison, and
any rule after that is an operator choice between player guidance and enforcement. `sv_mincmdrate` and
`sv_maxcmdrate` do not exist in this engine and should not be tuned.

## Already settled: do not re-open without new evidence

- `cl_lc`/`cl_lw` as a self-handicap: refuted.
- HLStatsX hits/shots as registration: it measures accuracy.
- `sv_unlagsamples 1`: 20 gave no lag compensation on jitter spikes.
- `sv_maxunlag 0.3`: the ceiling clamped 3 of about 208k shots in a week, and none on clean enemy shots.
- `sv_unlag_estimator`: off, from the A/B above.
- The 1500 gate under `-absgrid`: it raised achieved fps from about 690 to 1000 at no CPU cost.
- Rewind health: misses around 0.02%, not tied to any instance.
- `cl_updaterate 102`: phase-locked at 100/s; players cannot raise it.
- `ex_interp` 0.01 against 0.02: not measurable server-side.
- Long door holds: game door code, not step rate.
