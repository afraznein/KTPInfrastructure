### lan-web: static assets cache for a year by content hash; signed-out event pages for 30 s (2026-12-07)

- Every `/static/` link a page renders carries `?v=<content hash>`; that exact URL answers
  `Cache-Control: public, max-age=31536000, immutable`. An unversioned or stale-hash URL gets no
  Cache-Control, as before.
- Signed-out views of the public event pages (`/schedule`, `/bracket`, `/teams`, `/team/<id>`, `/watch`,
  `/stations`, `/rules`, the static `/match/<slug>/` shells, the `/<year>/` archive and the rest of the list in `app/caching.py`) answer
  `public, max-age=30` with `Vary: Cookie`.
- Any request carrying the session cookie, and any response that sets one, answers `private, no-store`.
  A route that sets its own Cache-Control keeps it (the stats gate and the report pages already do).
