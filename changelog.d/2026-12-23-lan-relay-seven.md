### `provision`: the LAN relay, proxies and stats rows follow one server count (2026-12-23)

Follow-up to the 7-server LAN layout. Three places still assumed 5 or could fall back to it.

- `lan-hltv-tunnel.sh relay` refuses to run without `NUM_INSTANCES` (or `HLTV_PORTS`) instead of
  assuming 5. It opens one public range for the count (28020-28026/udp for 7), then removes the range
  an earlier run left. A firewall error now fails the run; it used to be ignored.
- `prep-lan-artifacts.py` always wrote 5 HLStatsX server rows, so servers 6 and 7 would have had no
  stats. It now reads `NUM_INSTANCES` and `BASE_PORT` from `lan-deploy.conf` (or its `.example`);
  `--instances` and `--base-port` override.
- `provision-lan-dataserver.sh`, and the config generator it installs, place HLTV after the last game
  port when run on their own. They defaulted to 27020, which is a game port on a 7-server box.
  With 5 servers nothing changes.
- `docs/LAN_SETUP.md`: the manual copy step covers every instance and gives each its own `hltv_port`.
- LAN site: tests for 14 teams on 7 servers (slots, bracket, station picker, watch feeds). No code change.
- `docs/handover/SCHEMA_26_SHOT_HITGROUP_AND_REWIND.md`: the header said design only and the text named
  migration 040; it is built, and the migration is 041.

Deploy: none to the fleet. The data server relay still needs one run with `NUM_INSTANCES=7`.
