### sites: sponsor strip and "Backed by" section, one list per LAN edition (2026-11-28)

- `sites/wsdod-lan-2026/sponsors/<edition>.json` holds each edition's sponsors (name, optional
  https link, optional logo from `sponsors/logos/`, optional width/height and tier). `build_site.py`
  validates it, inlines each logo, and adds a footer logo row to every page of that edition plus a
  "Backed by" section on its home page. An empty list leaves the pages byte-identical, so Denver and
  Philly 2026 are unchanged. The 2025 list credits that event's backer, as ruled.
- Logos are painted as a single-colour CSS mask over the text colour, the same technique as the
  league site's sponsor bar, so one SVG reads on any theme.
- The build also writes `dist/assets/sponsors/<edition>.json`; lan-web reads the copy for its
  configured edition from `LAN_SITE_DIR` and shows the same logo row in its page footer. No new
  setting; nothing shows while the list has no logos.
- lan-web: `test_the_strip_matches_the_real_built_markup` now reads Philly from
  `dist/2026/index.html`, where the site build puts it since Denver moved to the root.
