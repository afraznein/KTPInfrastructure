### `scripts`: pinned SSH host keys are now enforced (reject by default) (2026-12-06)

`scripts/ktp_hostkeys.py` refuses a mismatched key, a wrong key type, or an unpinned
host by default: it prints the `KTP_HOSTKEY_MISMATCH` / `KTP_HOSTKEY_UNKNOWN` line and
raises `HostKeyRejected` inside `SSHClient.connect`, before any password or key is
offered. Warn mode ran on the data server from 2026-12-02 with no `KTP_HOSTKEY_`
line logged.

Emergency override: `KTP_HOSTKEY_OVERRIDE="<reason>"`. It still prints the full
refusal, then a `KTP_HOSTKEY_OVERRIDDEN` line with the reason, and connects. An
empty or whitespace-only reason does not override. `KTP_HOSTKEY_MODE` is retired:
`warn` no longer lets anything through, and a refusal says so.

New `config/known_hosts.fleet` holds the six pinned ed25519 keys in full (the
data server line also carries `api.ktpdod.com`). A test holds it equal to `PINS`.
The fleet-bound ssh/scp/rsync callers now pass `-o StrictHostKeyChecking=yes -o
UserKnownHostsFile=<that file>`: `provision/deploy-lan-web.sh`,
`scripts/assemble_daemon_tree.sh`, `scripts/mmr/division_fit.py` and
`scripts/mmr/momentum_fetch.py`.

The LAN box is not pinned (no confirmed key on record). The one script that
reaches it, `sites/wsdod-lan-2026/lan-stats/insert_captures_lanbox.py`, is refused
until its key is added to `PINS` and `config/known_hosts.fleet`.

Deploy: reinstall `/usr/local/bin/ktp_hostkeys.py` with `ktp-install`. The four
installed scripts that import it are unchanged. `hltv-demo-renamer` keeps the
module it loaded at start until its next restart.
