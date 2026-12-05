### CI and build hygiene from code pass 2 (2026-12-04)

- Tier 2 writes its heartbeat marker only for `main`'s push and nightly runs. A
  manual run from any branch, or with an unstaged `matchhandler_version`, no
  longer pages as "main failed" or hides a red nightly. `preprod` is gone from
  its `pull_request` branches.
- AMXX image: each optional module copy's `|| true` is grouped, so a failed copy
  of `ktpamx_i386.so` or `dodx_ktp_i386.so` fails the build.
- `extract-artifact.sh` copies into an empty staging directory and keeps a
  per-image manifest, so a file dropped from an image leaves the dated artifacts
  directory (from the second extraction after this change) while a directory two
  images share keeps the other image's files.
- Coordination gate: a state file with no readable `status:` line is refused with
  its own message instead of counting as active, and GitHub's published SSH host
  keys replace `ssh-keyscan`.
- `actions/checkout@v6` on the four GitHub-hosted workflows still on v4; the
  support docroot is gone from the icon notes.
