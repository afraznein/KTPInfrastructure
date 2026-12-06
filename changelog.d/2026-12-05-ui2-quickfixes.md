### sites: dodworldseries.com quick fixes from the second UI pass (2026-12-05)

- `/2026/` no longer scrolls sideways on a phone. The award result tables are drawn by script into a
  panel with no scroll wrapper, and they inherited the match log's 520 px floor, so a 390 px phone got a
  560 px page. Those tables are now `logtable fit` (no floor) inside a `scrollbox`.
- Page headings match the nav label and the tab title: News, Group stage, Map-skip vote, Servers,
  Watch, Playoffs, Placements, Demos, Photos. The held placeholders use the same names.
- `/register` is titled "Register a team" until the visitor has a team, then "My team".
- Staff tab titles carry the edition, like every other page.
- The staff link row lines up with the page (`padding-block` instead of `padding`, which cancelled the
  side padding) and has an "Edition and terms" link for master staff.
- `/admin/terms` names the edition instead of its internal key, with Philly 2027 and America/New_York
  as the examples.
- Wording: "roster places" on `/register` (venue seats stay "seats" on `/registration`); a rename is
  described as held until staff confirm it, not as a new review; the invite SteamID hint says what it
  does (shows league history beside the invite); the front page's feedback hint and subject list no
  longer talk about the old LAN site or "next year".
- `/teams`, `/seeds` and `/mapskip` no longer print the request time as "Updated" / "Pulled".
- "TAP Esports Center" everywhere, including the calendar feed.
- "New link" on an invite and "Confirm team checked in" ask first.
- `robots.txt` ships with the static build (staff, API, sign-in and invite paths disallowed), and the
  Philly 2027 front page has a `<noscript>` line with the register link.
