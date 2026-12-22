# Deploy manifest

Every script we install on a live host is recorded in a manifest on that host:
which file, its md5, and the repo commit it came from. There is no version string
inside the scripts. A hand-bumped label goes stale the first time someone forgets
to bump it, while the bytes cannot, so the installed file stays byte-identical to
its git blob and the manifest says which blob.

## Where it lives

One format, two places, so no host needs sudo to record an install:

| who installs | manifest |
|---|---|
| root (data server, `/usr/local/bin`, `/etc/...`) | `/usr/local/share/ktp-infra/DEPLOYED.tsv` |
| any other user (`dodserver` on the game hosts) | `~/.ktp/DEPLOYED.tsv` |

`KTP_MANIFEST` overrides both. The file is append-only: a header line, then one
row per install. A path's current state is its **last** row.

```
installed_path  md5  source_repo  source_commit  source_path  deployed_at_iso  previous_md5  deployed_by
```

Tab-separated. `source_commit` is the full 40-hex sha. `previous_md5` is what
was there before, or `-` for a new file.

## Installing: `scripts/ktp-install`

Where the repo is checked out (the data server's `/opt/ktp-infra`, after a
deliberate `git fetch`):

```bash
ktp-install --repo /opt/ktp-infra --commit <sha> --src scripts/hltv-restart-all.sh \
            --dest /usr/local/bin/hltv-restart-all.sh --expect-md5 <md5 there now>
```

Where there is no checkout (the game hosts), push the bytes first and vouch for
them with the blob's md5, taken where the repo is:

```bash
git show <sha>:monitoring/fleet-health/ktp-fleet-health.sh | md5sum     # on the workstation
ktp-install --file ~/ktp-fleet-health.sh.push --source-repo KTPInfrastructure \
            --commit <full sha> --src monitoring/fleet-health/ktp-fleet-health.sh \
            --blob-md5 <that md5> --dest ~/ktp-fleet-health.sh --expect-md5 <md5 there now>
```

A filled template (`ktp-scheduled-restart.sh`, `hltv-api.py`, `ktp-backup.sh`)
cannot equal any blob, because the filling is the point. Install it with
`--template`, naming the `.example` it was filled from; the row records the
template's commit and path and the filled file's md5:

```bash
ktp-install --file ~/ktp-scheduled-restart.sh.filled --template --source-repo KTPInfrastructure \
            --commit <full sha> --src scripts/ktp-scheduled-restart.sh.example \
            --dest ~/ktp-scheduled-restart.sh --expect-md5 <md5 there now>
```

What it does, in order, and why each step is there:

- **Refuses unless the destination's md5 is `--expect-md5`** (`-` for a new file).
  An install is a compare-and-swap, so a hand edit made since you last looked is
  never overwritten silently.
- **Refuses a no-op** when the destination already has the new bytes.
- **Banks the outgoing file** in `/var/backups/ktp-install/` (root) or
  `~/.ktp/backups/` (others), named with its md5, and checks the copy. Never
  inside a docroot.
- **Writes `<dest>.new`, checks its md5, then `mv`s it over**, keeping the old
  file's mode, and reads the result back.
- **Appends the manifest row** under a file lock, and refuses to append under a
  header it does not recognise.

## Recording what is already right: `ktp-install --record-only`

An install is a copy, so it refuses a no-op. That guard is correct and it left
one state unreachable: a file that is **already the right bytes but was never
recorded** could not be recorded, because the only way into the manifest was
through a copy that would not happen. `--report` went on indicting it and
nothing could clear it.

```bash
ktp-install --record-only --repo /opt/ktp-infra             --commit <sha> --src scripts/foo.sh --dest /usr/local/bin/foo.sh
```

It hashes what is on disk, resolves the blob at that commit, and appends the row
**only if they are equal**. It writes no file, banks no backup and changes no
mode.

Where there is no checkout holding the commit, supply the blob's md5 instead:

```bash
ktp-install --record-only --source-repo KTPInfrastructure --commit <full sha> \
            --src scripts/foo.sh --blob-md5 <md5 of that blob> --dest /usr/local/bin/foo.sh
```

The file on disk is still hashed and must equal `--blob-md5`. That the commit holds
those bytes is then your statement, the same trust a `--file` install places in you;
`--report --repo <a checkout of that repo>` prints `SOURCE-MISMATCH` if it was wrong.

It refuses: bytes that are not that blob; neither `--repo` nor both `--source-repo`
and `--blob-md5`; without `--repo`, a commit that is not 40 hex or an md5 that is not
32; `--blob-md5` together with `--repo` (the blob is read there); `--template` (a
filled template cannot equal any blob, so there is nothing to verify against);
`--file` or `--mode` (each names something other than the file being recorded); a
missing file; an `--expect-md5` that does not match; a duplicate of the path's
existing last row; and a manifest that does not parse.

A recorded row carries `previous_md5` **equal to** `md5`. The install path
refuses a no-op, so it can never write one — that is how a recorded row is told
from an installed one, with no new column.

⚠️ **Recording says which blob these bytes are, not that they are the newest.**
Record an old commit and `--against-ref` still reports `STALE`. The row is
honest; the file is still behind.

## Retiring a path deleted on purpose: `ktp-install --record-removed`

A file that was recorded and then deleted on purpose reads `MISSING` for ever, and
deleting its rows by hand would break the append-only rule. This appends a tombstone:

```bash
ktp-install --record-removed --source-repo KTPInfrastructure --commit <full sha that dropped it> \
            --dest /usr/local/bin/foo.sh
```

It deletes nothing. The row keeps the last row's `source_repo` and `source_path`, and
its md5 is 32 zeros: a `ktp-install` older than this mode rejects a whole manifest over
any md5 that is not 32 hex, so with zeros it keeps working and still says `MISSING`.

It refuses: anything still at the path, a dangling symlink included; a path with no row;
a path already retired; a `--source-repo` that is not the last row's; without `--repo`, a
commit that is not 40 hex; with `--repo`, a commit that still holds the source; and any
flag that describes a file. Installing or recording the path again ends the retirement.

## Checking: `ktp-install --report`

Reads every manifest that applies on the host and compares each recorded path's
current md5 to its last row.

| state | meaning | exit |
|---|---|---|
| `OK` | bytes match the last row | 0 |
| `TEMPLATED` | a filled template, bytes match the last row | 0 |
| `DRIFT` | the file changed since it was recorded | 1 |
| `MISSING` | the file is gone | 1 |
| `REMOVED` | the file is gone, and its last row says that was on purpose | 0 |
| `REAPPEARED` | the last row says removed, but something is at the path again | 1 |
| `SOURCE-MISMATCH` | with `--repo`: the recorded commit does not hold those bytes | 1 |
| `UNTRUSTED` | no manifest, an empty one, or one that does not parse | 2 |

It fails closed: a manifest that cannot be read proves nothing, so it is never
reported as clean.

🔴 **The exit code is HOST-WIDE, so it cannot be one install's verify step.** One
unreconciled row anywhere on the box makes every run exit 1, including runs about
a file that is perfectly current — and over 120 recorded paths that is the ordinary
state, not an incident. A deploy whose pass criterion reads *"`ktp-install
--report` exits 0"* therefore has a criterion no install can reach, and two
entries in the deploy ledger had to be verified by other means because of it.
➡️ **Assert the ROW you installed** — `OK` for that path, or `CURRENT` under
`--against-ref` — from the per-row output, and leave the exit code to the
whole-host question it answers. ⛔ **And do not count a word in that output:**
nine `scripts/*drift*` paths are recorded files whose own NAMES carry it, so
`grep -c drift` counts them alongside any real `DRIFT` row. Read the rows.

⚠️ **A row that is behind reads as `DRIFT` even when the installed bytes are the
merged ones**, because `DRIFT` compares the file to its last row and says nothing
about the repo. The remedy is `--record-only`, and its `--repo` must be a checkout
of **that row's own `source_repo`**: the blob is resolved there, and `source_repo`
is taken from that checkout's `origin` remote (its directory basename only when
there is no remote), so the deploy checkout cannot record a row whose source is a
different repo. Pass `--source-repo` only to spell the existing row's name, never
to relabel the repo the blob came from.

⚠️ **A clone made from a git bundle names the bundle FILE as its origin**, so the
name derived from it is the bundle's filename (`KTPInfrastructure.bundle`), not the
repo. `--record-only` from such a clone needs `--source-repo` spelling the existing
row's name, and `--report` does not catch the mislabel: a row with the wrong name
still reads `OK`, and under `--against-ref` it reads `OTHER-REPO`, which exits 0.

⚠️ **A clean report covers only what has been recorded.** A script installed by
hand, without `ktp-install`, is in no manifest and is invisible to `--report`.
`docs/LIVE_SCRIPT_INVENTORY.md` lists what is live and not yet recorded.

⛔ **And that inventory answers a weaker question than this report does, by
construction: it has no installed bytes to compare, only a commit someone pinned
once.** `--against-ref` reads the file on the box; nothing in a checkout can.
`scripts/check-live-script-inventory.py` is the half that *is* checkable from
here — it verifies each row's md5 against its own pinned blob, and makes a row
whose source has moved past the pin carry a `SUPERSEDED` token so the inventory
says which of its rows have gone mute instead of leaving a reader to guess. It
reports zero verified live claims unless handed an `md5sum` file off a host, and
it is wired into `config-tests.yml`. A row only stops being `SUPERSEDED` by being
re-measured on the box — ideally into a manifest here, which is the point.

## Freshness: `ktp-install --report --repo DIR --against-ref REF`

🔴 **The table above answers "untouched since install", not "current".** They read
identically -- both print `OK` -- and only one of them is the question anybody
means. A file nobody has edited reports `OK` forever while the repo merges past
it, because the bytes still match the row and the *row* is what went stale. That
is how the Tier 2 stack-drift checker ran superseded logic for weeks with this
report calling it healthy, and it is the ordinary state of `/usr/local/bin`:
nothing installs these files, a person copies them.

`--against-ref` resolves each row's `source_path` at REF and compares the
**installed bytes** to what REF holds.

| state | meaning | exit |
|---|---|---|
| `CURRENT` | the installed bytes are REF's bytes | 0 |
| `STALE` | untouched since install, and REF has moved past it | 1 |
| `SOURCE-GONE` | REF no longer holds that `source_path` (renamed or deleted) | 1 |
| `OTHER-REPO` | the row names a different `source_repo`; not compared | 0 |

`DRIFT` and `MISSING` outrank freshness -- a file edited in place is reported as
edited, not as stale. A ref that does not resolve, or `--against-ref` without
`--repo`, is `UNTRUSTED` (2): a freshness check that could not run must not read
as fresh.

### The baseline is checked, because this is where the check was blind

🔴 **A ref under `refs/remotes/` is this checkout's CACHE of someone else's
branch, and nothing on a box keeps it current.** Measured on the data server:
the deploy checkout's `origin/main` was **214 commits behind** GitHub's, so every
row compared against it printed `CURRENT` and the report exited 0. The gate was
reporting a healthy estate *because* its own reference had gone stale — the
failure ran in the reassuring direction, and nothing contradicted it.

🔑 **The rule the rest of this file already states, applied one level up: a check
that must not read as fresh when it could not run must equally not read as fresh
when it ran against last week.** So `--against-ref` asks the remote whether that
ref is the branch's tip (`git ls-remote`; **no fetch, nothing written**) and
exits `2` naming **both** shas when it is not.

| the ref you passed | what happens |
|---|---|
| `origin/main`, or any `refs/remotes/<remote>/<branch>` | checked against the remote; `UNTRUSTED` (2) if it is not the tip, unreachable, or caches a branch that is gone |
| a 40-hex sha, a tag, `HEAD`, a local branch | run and **labelled** `pinned` — it claims nothing, so refusing it would be noise, but a `CURRENT` against it must not be quotable as *current with main* |

**The first line of every `--against-ref` run is that baseline**, naming the ref,
its resolved sha and how it was settled. ⚠️ **It is a header, not a row** — a
parser keying on the state token must skip it (`scripts/ktp-install-freshness.sh`
does, and refuses outright if it is missing, since an installed copy predating
this check reports `CURRENT` against anything).

⛔ **This does not make a fetch pointless.** The check tells you the reference is
stale; only a fetch makes it current. The two together are what turn *"it says
CURRENT"* into something worth quoting.

## Planning the installs: `ktp-install --plan --repo DIR --against-ref REF`

**The deploy step this estate has never had.** Not because a puller is hard —
because nothing could say *what* is owed. `/usr/local/bin` is installed by a
person remembering to copy a file, and the commands were written out by hand each
time, which is where the mistakes were: one deploy packet named a PR's merge sha
as `--commit` rather than the ref the freshness guard would compare against,
which refuses on every later run.

```bash
ktp-install --plan --repo /opt/ktp-infra --against-ref origin/main
```

It **writes nothing**. It prints the `ktp-install` commands that would bring every
`STALE` row up to `REF`, each pinned twice to bytes measured in that run:

- `--expect-md5` to what is on the box, so **a plan that has gone out of date
  refuses instead of clobbering** — including a hotfix someone applied after you
  generated it;
- `--blob-md5` to what `REF` holds, so **a file staged out of the wrong tree
  refuses too**.

A plan can go out of date. It cannot install the wrong thing.

It is reachable **only** through a baseline that was checked against its remote,
so it cannot emit commands that install a stale commit's bytes as though they
were current. 🔑 **That ordering is the point and it is the operator's own
sequencing ruling: the gate is what makes the deploy step safe to generate.**

The emitted `git show` reads the checkout **at a sha, not at a branch**, so how
stale that tree's refs are does not matter — those bytes either hash to
`--blob-md5` or the install refuses. That is why the plan may be generated from
`/opt/ktp-infra` even though installing *from* it is refused.

Exit `0` nothing owed, `1` a plan was emitted, `2` untrusted. ⚠️ **`1` is the
productive outcome here**, which inverts the usual reading — and ⛔ **never pipe
it**: a pipeline reports the last command's status.

⛔ **Two things it deliberately does not do.** It is **not a dependency order** —
an import-level dependency between two planned files is not derivable from a
manifest, and the ones we know are named in
`docs/runbooks/INSTALL_FRESHNESS.md`. And it covers the **recorded estate only**:
a file nobody installed with `ktp-install` is in no manifest and cannot be stale
here, which is `docs/LIVE_SCRIPT_INVENTORY.md`'s half. `DRIFT`, `MISSING`,
`SOURCE-GONE` and `SOURCE-MISMATCH` rows are listed under `NOT PLANNED` with
their reason rather than turned into commands — each needs a decision a generator
must not make.

⚠️ **A shallow clone cannot answer the provenance leg.** `--repo` also re-checks
each row against its *recorded* commit, and a commit the checkout does not carry
is noted rather than counted -- `actions/checkout` is shallow by default, so
treating "I do not have that commit" as a mismatch would fail every run for the
wrong reason. Use `fetch-depth: 0` when you want the provenance leg to mean
something.

**This is the destination-side twin of `scripts/ktp_script_freshness.py`.** That
one refuses to touch the fleet *from* a checkout behind `origin/main`; this one
asks whether what is already installed *on* a host equals `origin/main`. Neither
sees the other's failure, and both exist because a rule applied from memory is a
rule applied sometimes.

`ktp-verify-deploy` imports `ktp_script_freshness` at module level, so the two install together.
Installed alone, a verifier that gave a wrong answer becomes one that gives none: it fails at import,
before `main()` runs.

Installed, the guard reads this manifest. A copy outside any checkout runs when its bytes have the
md5 of its last row **and** are *some* committed version of that row's `source_path` on the fetched
`origin/main`, in `KTP_FRESHNESS_REPO` (default `/opt/ktp-infra`) — not necessarily the tip. ⚠️ **So the
guard no longer refuses a copy that is merely behind**: cron has no checkout to refresh, and refusing one
left the nightly soak with no verdict rather than a stale one. It says `is BEHIND … but unedited` on
stderr and carries on; bytes that are no committed version of that path are refused as before, and a
copy inside a checkout is unchanged. `ktp-install --report --against-ref` is what turns a behind copy
back into an install. Install the script with `ktp-install`, never `cp`, or
the verifier refuses every run with "no deploy manifest records it"; install the guard module beside it
from the same commit, since an older guard has no installed-copy rule at all.

## Installing from CI: `ktp-ci-install`, allowlisted paths only

The plan above still needs a person to run it. For the scripts named in
`config/ci-install-allowlist.tsv`, `.github/workflows/ci-install.yml` runs the
installs itself through `/usr/local/sbin/ktp-ci-install`, which calls `ktp-install`
with both md5 pins and refuses anything off the list, unrecorded, or hand-edited.
Its second job fails on every recorded script off the list that is stale or whose
source left `main`. Scope, trust model and operator steps:
`docs/runbooks/CI_INSTALL_ALLOWLIST.md`.

## Where a backup of an installed script goes

**Not `/usr/local/bin`.** That directory is on `PATH` and is what every cron entry
resolves against. A backup left beside the live copy is also counted by the freshness
and integrity checks, so it reads as deployed surface rather than as a spare.

Backups of installed scripts go in **`/root/ktp-script-backups`**, mode 700. There was
no documented destination until 46 of them had accumulated in `/usr/local/bin` on the
data server, and the two directories being used were in no document at all -- so a move
"back to the documented home" had nowhere to go.

**A backup marker must be a SUFFIX, never a substring anywhere in the name.** Match
`.bak`, `.bak-*`, `.bak.*`, `.pre-*`, `.prev`, `.orig`, `.old`, `.save` or a trailing
`~`. The reason is concrete: `ktp-backup-watchdog.sh` is a live, cron-invoked script
whose own name contains `-backup-`, so a `*-backup-*` sweep carries it out of the
execution path. That sweep also inflates the count by one, which is how the wrong
figure ends up in the ticket that asks for the move.

**Copy, verify by hash, then remove -- in that order, and never `mv`.** The destination
must be proved to hold every file, compared by md5 rather than by count, before
anything leaves the source. A move that half-completes in a directory on the execution
path is the one outcome worth designing against, and a rename is a move: it leaves
nothing behind to fall back to.
