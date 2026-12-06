### scripts: the ban-list publisher refuses a list over the plugin's 1024-row cap (2026-12-06)

- `scripts/ktp-render-banlist.sh`: a rendered list with more than 1024 rows is refused (exit 1,
  previous list kept, `REFUSED` in the log). KTPAdminAudit 2.11.0 holds 1024 rows and keeps its old
  list when a file is longer, so without this every instance would freeze silently. The failed run
  fails the unit, and its `OnFailure` drop-in posts the alert (with the alert script's cooldown). The
  check runs before the "unchanged" test, so an over-cap list already in place keeps failing.
  `--allow-shrink` does not lift it.
- Install only once KTPAdminAudit 2.11.0 is on all 24 instances.
