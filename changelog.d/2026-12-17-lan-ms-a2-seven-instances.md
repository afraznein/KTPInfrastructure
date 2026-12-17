### `provision`: LAN provisioning for 7 game servers on the MS-A2 (2026-12-17)

The LAN 2027 box is a Minisforum MS-A2 (Ryzen 9 9955HX, 16 cores / 32 threads) running 7 KTP-stack
game servers, 7 HLTV proxies, the stock warmup and TeamSpeak. The orchestrator, `clone-ktp-stack.sh`
and the dataserver phase already derived HLTV from `BASE_PORT + NUM_INSTANCES`; the venue-day helpers
did not.

- `lan-change-ip.sh` restarted `hltv@27020..27024` by name. It now restarts one unit per generated
  `hltv-*.cfg`, and its verify line lists the ports actually on the box.
- `lan-hltv-tunnel.sh` defaulted to HLTV 27020-27024. Client mode now reads the box's `hltv-*.cfg`;
  relay mode and the fallback use `NUM_INSTANCES`/`BASE_PORT` (default 5). The public ports stay
  `28020 + index`, so 7 servers publish 28020-28026.
- `lan-hud-overlay.sh` defaulted to 27015-27019. It now takes every `~dodserver/dod-<port>` tree.
- `lan-deploy.sh` refuses to start when game ports, game clientports (port-10), HLTV and the warmup's
  27050/27040 overlap. The auto layout holds up to 10 instances.
- `lan-deploy.conf.example` documents 7. Every script still defaults to 5 when unset.
- `LAN-DEPLOY.md`, `docs/LAN_SETUP.md` and the warmup README carry the MS-A2 port plan and core budget.
  The load test for 7 instances at `sys_ticrate 1500` is listed as still owed.

Port plan for 7: game 27015-27021, clientports 27005-27011, HLTV 27022-27028, warmup 27050
(clientport 27040), frp public 28020-28026/udp. With 5 nothing changes.

Deploy: none to the fleet. Before the event, the frp relay on the data server needs re-running with
`NUM_INSTANCES=7` (it opens 28025-28026/udp and restarts `frps`), and the LAN site's edition record
needs a server count of 7.
