### `services/support-poller`: A2S replies must come from the queried server; HLTV matched by suffix (2026-12-02)

- `app/a2s.py` drops any datagram whose source is not the queried `(ip, port)`
  and keeps reading until the original timeout runs out, on the challenge, info
  and player reads alike. A stray or spoofed packet can no longer put a wrong
  map, player count or match state on `ktpleague.gg/servers`.
- `is_hltv` matches the proxy's `"<hostname> - HLTV"` suffix instead of "HLTV"
  anywhere in a name, so a player called e.g. "hltvfan" counts as a person.
- `deploy/support-poller.service`: the `TimeoutStartSec` comment no longer
  claims a worst case the code does not hold.
- `docs/LIVE_SCRIPT_INVENTORY.md` marks the `a2s.py` row `SUPERSEDED` until the
  file is reinstalled under `/opt/support-web`.
