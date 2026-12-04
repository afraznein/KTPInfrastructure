### `lan-web`: master staff set the registration terms and the edition record on the site (2026-12-03)

Opening or closing registration, and setting the close date, roster max, team cap, seats or fee,
needed a root shell on the data server and a restart. Master staff now do it on `/admin/terms`.
The values are stored per edition in `lan_settings` (`terms:<edition>:<name>`) and sit over the
environment settings, which stay as the defaults; emptying a value goes back to the default.
Each changed value is written with its staff-log row (`terms_set`, old and new) in one
transaction, and a save that changes nothing writes nothing. Regular staff get a 403. If the
stored terms cannot be read, registration counts as closed.

The same page keeps one edition record in the new `lan_editions` table: name, first and last day,
venue name and address, time zone, map pool, game-server count and a roster-lock time. The name
and time zone replace `LAN_EDITION_NAME` and `LAN_TIMEZONE` on every page when set. Nothing else
reads the dates, venue, map pool, server count or roster lock yet; they are there for the
calendar, roster-lock and check-in builds. Changes are logged per field (`edition_set`).

Migration `0032_edition_record.sql` adds `lan_editions`; apply it before the deploy. No terms are
changed by the deploy itself: with nothing set, every value is what the environment gave before.
