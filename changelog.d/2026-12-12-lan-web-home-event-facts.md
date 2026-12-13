### `lan-web` + WSDoD home: dates, venue, fee and close date come from the staff settings (2026-12-12)

- `/api/home` gains an `event` object: the dates, venue name, address, entry fee, registration
  close date and roster max that staff set on the Edition and `/admin/terms` pages. Anything
  unset is `null`, and an unreadable close date is left out rather than failing the feed.
- The home page fills its "What's settled" list from it: Dates, Venue, Teams (from the cap and
  roster max), Entry fee and Registration closes, plus the address link in the hero. A staff edit
  shows within the feed's cache time, with no site rebuild.
- With no script, or when `/api/home` fails, the page keeps the built text. The built Teams line
  now says up to 14 (the 12-12 cap ruling).
- The address drops any leading part the venue name already says, so the home page never prints
  the same place twice however the two fields were typed.
