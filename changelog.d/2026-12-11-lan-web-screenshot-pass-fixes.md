### `lan-web`: fixes from the 12-11 screenshot pass (2026-12-11)

- `/registration` and `/register`: in "How it works", the "Teams" link in step 3 became a grid cell
  of its own, breaking the sentence and hiding its comma. Each step's text is now one cell.
- `/schedule` and team pages: the calendar links are shown only once the edition has dates.
  Before that `/schedule.ics` answers 404, so the links led nowhere.
- `/news` redirects to `/announcements` (the header calls that page News).
- The Staff header link is no longer red; red is kept for errors and live states.
- The staff "Also post to Discord" checkbox sits beside its label instead of centred.
