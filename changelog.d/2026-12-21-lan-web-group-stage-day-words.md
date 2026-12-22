### lan-web: rules and playoffs pages stop calling the group stage "Saturday" (2026-12-21)

- `/rules` and `/bracket` say "group schedule" and "group standings", matching `/schedule`. The 2027
  group stage opens on Friday evening.
- The day names left on `/rules` (draft, group day, playoff day, Play-in evening) come from the
  edition's dates. An edition with no dates reads Friday, Saturday and Sunday as before.
- The regenerate-bracket prompt, the held-bracket note, the map-skip pages, the check-in reset hint
  and two staff error messages lose "Saturday" the same way.

No rule changes, no migration. Deploy: lan-web only, after the timetable change it builds on.
