### WSDoD staff pages: phone layout, confirms, labels (2026-12-06)

- `/admin` on a phone: each team's roster is a closed disclosure (pending teams open), roster
  rows stack so Make captain, Remove and edit stay on screen, the announcement box no longer
  demands 22rem, the grant and add forms wrap, and the staff links are one scrolling line.
  Form controls on staff pages never grow past the screen.
- Confirms on Remove player (warns when it is the captain, and that the paid mark goes),
  Make captain, every Publish and Unpublish (naming what it shows or hides), Grant staff and
  Place free agent.
- Every visible control on the staff pages has a label or `aria-label`, and staff table
  headers are `<th scope="col">` (the staff log's header row was `<td>`).
- `tests/test_phone_layout.py` now covers the staff pages; `tests/test_staff_a11y_confirms.py`
  scans every `admin*.html` for unnamed controls and unscoped headers.

Deploy: lan-web only, no migration.
