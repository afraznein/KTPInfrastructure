### `hltv-api`: accept-both key window for rotation, actor on `/restart` (2026-12-02)

- `scripts/hltv-api.py.example` accepts `PREVIOUS_AUTH_KEY` / `HLTV_API_KEY_PREVIOUS`
  alongside the current key, only while it is non-empty. Both compares use
  `hmac.compare_digest` and both always run. A previous key equal to the current
  one is ignored.
- Every request's log line names the key that matched (`key=current`,
  `key=previous` or `key=none`), never the key, so a rotation's window can be
  closed once `key=previous` stops appearing.
- `/restart` logs `X-Admin-Actor`, printable ASCII only and capped at 64
  characters (`-` when absent).
- Not live until it is installed as `/home/hltvserver/hltv-api.py` and
  `hltv-api` is restarted; `hltv-restart-all.sh` does not restart it.
