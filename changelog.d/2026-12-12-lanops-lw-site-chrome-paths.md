### WSDoD site: one URL for the shared sheet, script and font (2026-12-12)

`sites/wsdod-lan-2026/build_site.py` no longer copies lan-web's `chrome.css`, `chrome.js`
and fonts into `dist/assets/`. The static pages link lan-web's own `/static/` URLs with the
same `?v=` content hash lan-web's templates add, so a visitor moving from the home page to
`/teams` downloads them once, and the static half now gets lan-web's year-long cache header
for them. A build whose hash is behind the running lan-web is served the current file
without that header.

The READMEs say the `wsdod-lan-2026` directory holds every edition. Renaming it is a
repo-only change, left for a week when fewer lan-web branches are open.
