### LAN provisioning: restart pin map, HLTV NOTRACK, rc.local audit range (2026-12-21)

- `scripts/ktp-scheduled-restart.sh.example`: on a host with more than 4 CPUs the nightly restart
  now pins from the `PORT_CPU_MAP` line in `/usr/local/bin/ktp-apply-chrt.sh` (the ktp-chrt
  timer's map), read as data and validated, and falls back to the fleet 4c/8t map if it is missing
  or malformed. The four fleet baremetals carry exactly the fleet map there, so their pinning does
  not change; Chicago keeps its fixed map. The LAN box stops being re-pinned by the timer after
  every restart, and 27020-27021 are pinned at restart too.
- `provision/provision-gameserver.sh`: new `--hltv-notrack <lo:hi>` bypasses conntrack for an HLTV
  range another script installs. `provision/lan-deploy.sh` passes it when `ENABLE_DATASERVER=true`.
  The rc.local HLTV block is inserted once instead of twice.
- `provision/expected-rc-local.conf`: the NOTRACK patterns match any range starting at 27015, so a
  7-server LAN box no longer reads as drift.
- lan-web `DEFAULT_FEEDS` is 7 (the MS-A2), used only when the edition has no server count.

Deploy: the restart script is production-critical on all 24 fleet servers and needs an operator go
before it is installed anywhere. lan-web only for the feed default.
