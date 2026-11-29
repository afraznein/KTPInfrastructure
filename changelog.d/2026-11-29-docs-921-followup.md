### docs: CPU placement, netcode list and feature matrix checked against source; engine build 1126 is live (2026-11-29)

Follow-up to the 2026-11-28 docs refresh, which listed these parts of `docs/TECHNICAL_GUIDE.md` as
not re-verified.

- CPU placement: checked against `provision/expected-cmdline.conf`, `expected-timers.conf`,
  `provision-gameserver.sh` and `scripts/deploy-chrt-service.sh`. The paragraph was right. The
  Chicago row and the host-tuning summary said every host is CPU-isolated; only the bare metals
  are, and the VPS pins one instance per vCPU with one sharing the housekeeping vCPU.
- Netcode list: engine defaults checked against `rehlds/engine/sv_user.cpp` and `host.cpp`, fleet
  values against `config/online/dodserver.cfg.example`, client bounds against `ktp_cvar.sma`. One
  sentence had the `sys_ticrate 1000` cost under `-absgrid` wrong (it was about 31% of grid frames,
  not ~25fps). The claim that the client caps `cl_updaterate` at 102 is now marked as reported, not
  verified.
- Feature comparison matrix: stock AMX Mod X needs Metamod, so that column no longer says it does
  not. The cvar-detection rows now match the plugin (a query rotation answered through the engine
  callback; latency is tier size times tick, not a fixed "<2s"), and the unsourced "15-90s" for
  other stacks is gone.
- `docs/DEVELOPMENT_HISTORY.md`: engine build `3.22.0.1126-dev` was verified live on all 24
  instances on 11-28; the text no longer stops at "staged".
