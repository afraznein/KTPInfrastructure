### lan-web: a match report lists the demos of its game or series (2026-12-07)

- `/reports/<match>/` (every tab) gains a Demos panel: the demos uploaded on `/demos` against the
  Saturday game or the playoff series the nightly batch linked the report to (`schedule_id` /
  `bracket_id`, migration 0039), each with its download link. A playoff map lists its series' demos.
  An unlinked report, a linked one with no demo yet, and a failed read each say so and point to `/demos`.
