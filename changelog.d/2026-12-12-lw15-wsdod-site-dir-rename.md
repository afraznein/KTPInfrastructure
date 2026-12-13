### WSDoD site: `sites/wsdod-lan-2026/` is now `sites/wsdod/` (2026-12-12)

The static site's directory holds every edition, so it drops the 2026 from its name. The build
script, tests, `.gitignore`, `scripts/audit-static-pages.py`, the lan-web tests and the
`LAN_MATCH_SLUGS` dev default follow it. Nothing deployed reads the repo path, so no live path
or URL changes.

Kept on purpose: `LAN_SITE_MOUNT`'s `/2026` default (the 2026 archive's public URL),
`app/static/wsdod-lan-2026.png` (a public `/static/` URL), the `philly-2026` default edition
(dev and the test suite depend on it; production sets `LAN_EDITION`), and
`templates/index.html` (still rendered at `/` in dev and read by a test).
