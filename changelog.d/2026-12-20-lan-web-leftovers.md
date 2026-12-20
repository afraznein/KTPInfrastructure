### lan-web: roster-lock form, animated upload metadata, no network in tests (2026-12-20)

- `/admin/rosters` no longer shows the Make invite link form once rosters are locked (or the
  roster window is otherwise shut); a short note says why and points to Add player. The route
  already refused the submit.
- Animated PNGs and every GIF now lose their metadata on upload, frames untouched: an APNG drops
  its `eXIf`, `tEXt`, `zTXt`, `iTXt` and `tIME` chunks and anything after `IEND`; a GIF drops
  comment blocks, application extensions other than looping and its colour profile (XMP among
  them), and anything after its trailer. An APNG whose EXIF says it is rotated is refused, as an
  animated WebP already was, and a GIF or PNG whose framing cannot be read is refused rather than
  stored. `tools/strip_photo_exif.py` covers stored files of both kinds too: run it after deploy
  (dry run first) to clean any already in the gallery.
- The test suite refuses real `urlopen` and httpx calls and fails any test that reaches for one,
  since the app swallows most send failures and an unstubbed call would otherwise pass silently.

No migration. Deploy: lan-web only.
