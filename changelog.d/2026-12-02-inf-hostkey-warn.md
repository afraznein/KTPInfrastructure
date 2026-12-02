### `scripts`: SSH host keys are checked against pinned fingerprints (warn mode) (2026-12-02)

Every paramiko connection a fleet script makes used `AutoAddPolicy`, so whatever
answered at a fleet address was accepted and then sent the fleet password. New
`scripts/ktp_hostkeys.py` holds the SHA256 fingerprint of each host's ed25519 key
(the five game hosts and the data server) and a policy every script now connects
through. In this release a mismatch or an unpinned host prints one stderr line
starting `KTP_HOSTKEY_MISMATCH` or `KTP_HOSTKEY_UNKNOWN`, naming the host, the
address, the pinned fingerprint and the presented one, and the connection goes
ahead. `KTP_HOSTKEY_MODE=reject` refuses instead; an unrecognised value also
refuses. The next release makes reject the default.

`ktp_hostkeys.py --check-known-hosts [FILE]` compares a known_hosts file (default
`~/.ssh/known_hosts`, hashed entries included) or `ssh-keyscan` output with the
pins: exit 0 match, 1 mismatch, 2 could not look.

Freshness-guarded fleet writers list `ktp_hostkeys.py` in `also`. Installed copies of
`ktp-verify-deploy`, `ktp-precache-audit`, `hltv-demo-renamer.py` and
`ktp-tier2-stack-drift.py` import it from `/usr/local/bin`, so it installs first
(`docs/runbooks/INSTALL_FRESHNESS.md`). Nothing changes on the data server until those
are reinstalled.
