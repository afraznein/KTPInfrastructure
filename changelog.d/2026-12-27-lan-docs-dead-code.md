### LAN site: docs caught up, unused code removed (2026-12-27)

- `sites/lan-web/README.md` lists migrations 0030 to 0042 and four tools it left out.
  `.env.example` has every variable the app reads, and says `LAN_SEATS` also caps matches at once.
- Comments on the map-skip vote, the vote-close button and the hand-kept playoff clock match what
  the site does now.
- Ten names nothing used are gone, and so is `tools/reset_for_event.py`, a retired stub.

No migration. The next lan-web deploy refuses until the box's copy of `tools/reset_for_event.py` is
removed, or it is run once with `--force-delete-box-only`.
