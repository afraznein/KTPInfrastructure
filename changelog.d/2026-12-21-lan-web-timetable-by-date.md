### lan-web: the schedule timetable goes by date, past midnight included (2026-12-21)

- The `/schedule` timetable is grouped by calendar date ("Friday 16 July"), in time order, with the
  venue's time zone named and a line pointing to the Playoffs tab for the last day. An edition with
  one day of group play keeps one table, now headed with its date.
- A round that starts or ends past midnight keeps its length and gets the right date on `/schedule`,
  the team pages, the next-match card, the bracket and both calendar feeds. Before, the feeds gave
  such a round an end earlier than its start. A start before 6 AM counts as the evening before.
- A round staff moved to Friday in an edition with no format of its own is listed on Friday; it
  stayed in the Saturday table before.
- Once Friday's rounds are finished, Saturday's first round is marked Next instead of Now until its day.
- On a phone the timetable's labels wrap instead of running off the side.
- Staff and public wording on `/schedule` says "group schedule", since it is not only Saturday.

No migration. Deploy: lan-web only.
