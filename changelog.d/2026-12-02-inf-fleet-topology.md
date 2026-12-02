### `scripts`: one fleet topology module (2026-12-02)

New `scripts/ktp_fleet_topology.py` holds the five game hosts' addresses, their
fleet aliases and the instance ports each runs, including Chicago's four
(27015-27018). It holds no credentials; those stay in `ktp_hosts.py`.

These now import it instead of restating the fleet: `ktp-verify-deploy.py`,
`precache_audit.py`, `hltv-demo-renamer.py`, `ktp-perf-rollup.py`,
`ktp-net-profile.py`, `deploy-restart-script.py`,
`monitoring/nightly_match_monitor.py` and the two `monitoring/fps_baselines`
tools. Each yields the same hosts and ports as before, checked against its old
literal in `tests/unit/test_fleet_topology.py`, except the two `fps_baselines`
tools, which used to probe Chicago 27019 and no longer do.

`deploy-to-fleet.py`, the support poller, `ktp_hostkeys.py` and the shell case
statements in `ktp-scheduled-restart.sh.example` and the crash reporter's
`install.sh` keep their own copies for now; the same test fails if any of them
disagrees with the module.

Installed copies of `ktp-verify-deploy`, `ktp-precache-audit`,
`hltv-demo-renamer.py` and `ktp-perf-rollup` import it from `/usr/local/bin`, so it
installs first (`docs/runbooks/INSTALL_FRESHNESS.md`). Nothing changes on the data
server until those are reinstalled.
