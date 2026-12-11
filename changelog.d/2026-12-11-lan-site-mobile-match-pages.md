### `wsdod-lan-2026`: match pages get the site header and stop scrolling sideways on phones (2026-12-11)

The Philly 2026 match pages had no site header, only a "Results" link, and on a 390 px phone the
whole page scrolled sideways because the scoreboard table (526 px) sat in an unscrolled box. They
now carry the shared header and footer, and the scoreboard scrolls inside its own box. The veto
steps no longer overprint (each row's words were separate grid cells) and count from 1, and the
score table's Half 1 / Half 2 / Final headings no longer run together.

The 2026 and 2025 brackets fit their box on desktop (the four rounds were 12 px wider than it, so
the Final was clipped) and read round by round on a phone. The archive tab strip no longer shows
a stray 1 px vertical scrollbar.
