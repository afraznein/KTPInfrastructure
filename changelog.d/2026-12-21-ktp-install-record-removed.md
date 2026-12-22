### ktp-install: record without a checkout, and retire a deleted path (2026-12-21)

- `--record-only` works without `--repo` when `--source-repo`, a full 40-hex `--commit` and
  `--blob-md5` are given. It still hashes the file on disk and refuses unless it equals that md5.
  The deploy tools hold the bytes and the commit, and the box has no checkout that does.
- `--record-removed` appends a tombstone for a recorded path that was deleted on purpose. `--report`
  prints `REMOVED` and counts it as fine; a file that comes back there prints `REAPPEARED` and does
  not. The tombstone's md5 is 32 zeros, so an older `ktp-install` still parses the manifest.
- `ktp-install-freshness.sh` treats `REMOVED` as fine too, or each tombstone would enter its
  non-fresh set and post.

No migration. Deploy: data server, `ktp-install` of `ktp-install-freshness.sh`, then `ktp-install`.
