### lan-web: AntiCheat setup deadline and demo round labels (2026-12-22)

- The AntiCheat setup rule tells international players to find Nein before Friday's first round, not
  "on Friday". The day comes from the event's schedule; an event with no early round reads "before the
  first round". An edition whose rules staff have already saved keeps its saved text.
- Demo labels read "Group R1", not "Sat R1", on `/demos`, in the upload list and in `/api/demos` and
  `/api/session`. The `sat:<id>` form value is a key and is unchanged, so existing demos keep their match.

No migration. Deploy: lan-web only.
