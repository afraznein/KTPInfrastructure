### WSDoD site: one header on every page (2026-12-05)

The static edition pages (`/`, `/2026/`, `/2025/`) now carry lan-web's own header:
`build_site.py` renders `lan-web/app/templates/_site_header.html` with Jinja2 and copies
`chrome.css` into `dist/assets/`, so there is one header definition and one stylesheet for the
whole site. Brand, links, edition chips and the first content sit at the same place on every
page, at 1920 px and 390 px, signed in or out.

- The same six links everywhere (Staff for staff), in the 1180 px column. The archives' in-page
  anchors moved into an "On this page" row at the top of their content, with the edition status
  and the fold control.
- The edition chips are a fixed second row of the shared header on every page, lan-web included.
- The Support KTP pill left the header; the footer keeps the sponsor link.
- The staff event-weekend row stays hidden until the schedule is drawn, for staff too; staff
  reach those pages from `/admin`. Once shown it is one scrolling line.
- `scrollbar-gutter: stable`; the sign-out button no longer picks up `site.css`'s button
  letter-spacing; both page families share the phone metrics, and the six links fit 390 px.
- The links follow the brand instead of the sign-in pill, so signing in does not move them.
- No signed-out-to-signed-in swap on load: the static pages paint the last known session from
  `sessionStorage` (lan-web pages write it too) and reconcile with `/api/session`, which now
  also returns `is_captain` so the pill reads the same on both.
- Footer: "KTP — Keep the Practice" pointed at `support.ktpdod.com`, which does not resolve; it
  now points at https://ktpleague.gg/ (U2-02).

`tests/test_header_parity.py` builds the static site and holds each page's header to lan-web's.
Deploy: rebuild the static site (needs `jinja2`) and copy `dist/`, and deploy lan-web, together.
