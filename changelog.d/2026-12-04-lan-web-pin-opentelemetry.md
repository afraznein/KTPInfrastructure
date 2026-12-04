### lan-web: hold `opentelemetry-api` below 1.46 (2026-12-04)

- `opentelemetry-api` 1.46.0 (published 2026-12-04 17:20Z) changed `get_logger`,
  and FastAPI 0.165's built-in telemetry calls it with the old signature, so
  every lan-web request raised `TypeError`. Every lan-web CI run since then
  failed, `main` included.
- `requirements.txt` now pins `opentelemetry-api<1.46`. Remove the pin once a
  FastAPI release supports 1.46.
- **Deploy note:** a lan-web deploy installs from this file. Without the pin, a
  deploy today would install 1.46.0 and break every page.
