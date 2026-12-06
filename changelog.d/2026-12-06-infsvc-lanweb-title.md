### lan-web: the app title names the running edition (2026-12-06)

- `app/main.py`: the FastAPI title was a fixed "WSDoD LAN 2026". It is now built from
  `LAN_EDITION_NAME`, else the `LAN_EDITION` key ("WSDoD LAN Denver 2027"), read from the
  environment because no database is reachable at import.
