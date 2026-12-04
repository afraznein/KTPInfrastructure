### `lan-web`: a dated announcements list (2026-12-03)

The site had one 240-character banner and no history, so a rule change "announced in a news post"
had nowhere to land. `/announcements` is a public list for the running edition, newest first, each
post with its date and time in the configured LAN time zone (and an "edited" time once changed).
It is linked from the event nav and the registration nav.

Staff add, edit and remove posts on that page. Each is one transaction with its staff-log row
(`announcement_add`, `announcement_edit`, `announcement_delete`); an edit records the old and new
text, a removal keeps the removed text in the log, and re-saving unchanged words writes nothing.
Posts are plain text with line breaks kept, never markup.

Migration `0031_announcements.sql` adds `lan_announcements`; apply it before the deploy. The
banner is unchanged.
