### `lan-web`: the nightly report batch takes official matches only, and one bad match no longer stops the night (2026-12-03)

`tools/build_lan_reports.py build` built a report for every match of the day whatever its type,
and refused the whole day if any match had a half with no end time.

- Only official `.ktp` matches (`match_type` 0, named in an allowlist) are built. A scrim, 12-man,
  draft, an overtime on its own match id, or a match with no type is held and printed as `HELD`
  with the reason. `--include <match>` builds one on purpose.
- A match with a half that never ended is held and the rest of the day builds.
- `--exclude <match>` holds any match by hand. That is also how a crashed half that still looks
  live is cleared: the live-match refusal ignores excluded matches and now names the matches it
  is waiting on.
- Both flags may be repeated and are remembered in the new `lan_report_scope` table, so a later
  `--rerun` needs neither again; each reverses the other. A dry run remembers nothing.
- `status` lists held matches, and staff see them on `/reports/` under "Held from the batch".
  The public page does not read the list.

Migration `0033_report_scope.sql` adds `lan_report_scope`; apply it before the next batch run.
The runbook `docs/runbooks/LAN_MATCH_REPORTS.md` is updated.
