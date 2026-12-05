### sites: the home page Staff link opens lan-web's admin, for staff only (2026-12-05)

- `design/prototype.html`: the 2027 nav's Staff link goes to `/admin` instead of jumping to the
  on-page Staff section, and it shows only when `/api/session` reports a signed-in staff account
  (the same rule lan-web's own nav uses). Everyone else no longer sees it.
