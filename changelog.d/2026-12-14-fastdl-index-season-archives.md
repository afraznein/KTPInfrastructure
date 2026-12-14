### `scripts`: the demo archive indexes season archive folders (2026-12-14)

`ktp-fastdl-indexes.py` now recognises `/demos/S<n>-ARCHIVE/` as a past season's archive
instead of a server. Before this, an archive rendered as a "server" whose match types were
`ATL1`, `NY1` and so on, each with 0 demos, and none of its demos reached the archive search or
`players.html`. S9's archived demos have never been findable by player for that reason, and
S10's 261 would have dropped out of `players.html` at the next hourly run after being moved.

- Each archive gets an index page listing its servers by city, then server and match-type pages
  one level deeper (`/demos/S10-ARCHIVE/<SRV>/ktp/`). Retention text reads "kept permanently",
  matching the folder's `.noprune`.
- `/demos` gains a "Season archives" section, newest season first (numeric, so S10 sorts
  above S9).
- Archived demos join the whole-archive search and the `players.html` join at their real
  `/demos/S<n>-ARCHIVE/<SRV>/<type>/<file>.dem` paths, searchable by `s10` / `season 10` /
  `archive`.
- Pages for live servers are byte-identical to before; `LAN-PHILLY2026` is still skipped.

Tests: `tests/unit/test_fastdl_indexes_season_archives.py` runs the generator against a temp
tree with a live server, `S9-ARCHIVE` and `S10-ARCHIVE`, and covers the archive index, the
deeper pages, newest-first ordering, the global search, the `players.html` hrefs, the LAN skip,
two identical runs, and live pages unchanged by the presence of archives.
