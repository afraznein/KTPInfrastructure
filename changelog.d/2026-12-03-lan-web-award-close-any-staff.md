### `lan-web`: any staff may close an award vote (2026-12-03)

The comments said only the event owner could end a vote, while `/admin/awards/toggle` already let
any staff close one. The rule is now the same on both paths: `POST /api/awards/{id}/close` takes
any LAN staff, and the comments and `docs/AWARDS_API_CONTRACT.md` say so. Closing was already
logged on both (`award_close`, `award_toggle` with the direction); tests now hold that for a
staff member who is not the owner. `LAN_OWNER_DISCORD_ID` still decides who the awards page offers
its own close button to. No migration.
