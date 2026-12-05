### sites: the WSDoD static pages get an icon, a share card and one title pattern (2026-12-05)

- `static/`: a favicon (`/favicon.ico`, 16/32/48 px), the same mark as `/assets/icon.svg`, a 180 px
  home-screen icon, and a 1200x630 share card (`/assets/share.png`, "WSDoD · Philly 2027").
  `build_site.py` copies them into `dist/` and refuses to let one overwrite a built file.
  `design/make_share_assets.py` draws them (Pillow, only when the artwork changes).
- Every page links the icons by a path relative to where it sits, so they resolve under `/2026` as
  well as at the root, and carries `og:image`, `og:url`, `og:site_name` and a `summary_large_image`
  Twitter card, so a link shared in Discord unfurls with an image.
- Titles follow lan-web's "Page · Edition · WSDoD": "World Series of Day of Defeat · Philly 2027 · WSDoD",
  "Results and stats · Philly 2026 · WSDoD", "Results · Philly 2025 · WSDoD", and match pages
  "A vs B · map · Philly 2026 · WSDoD". The edition pages and the legacy redirect stubs gain a canonical link.
- `/favicon.ico` resolves on the live site once `dist/` is redeployed: lan-web mounts `LAN_SITE_DIR` at
  `/` (with `LAN_SITE_AT_ROOT=1`) below every router, and no route claims `/favicon.ico`.
- `tests/test_build_head.py`: the files ship, every page's icon links resolve, titles follow the pattern.
